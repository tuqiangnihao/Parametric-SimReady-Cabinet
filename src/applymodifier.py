import bpy
import re
import sys
from collections import Counter, defaultdict
from importlib import import_module, reload
from pathlib import Path


HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# Blender 会在同一会话里多次载入此脚本。
if "layout" in sys.modules:
    layout = reload(sys.modules["layout"])
else:
    import layout

if "cabinet_properties" in sys.modules:
    cabinet_properties = reload(sys.modules["cabinet_properties"])
else:
    cabinet_properties = import_module("cabinet_properties")


PART_NAME = re.compile(
    r"SM_Cab.*_(?P<part>Door_[LRS]\d*|Drawer_[LR]?\d+_(?:Face|Bottom)|"
    r"Shelf_(?:\d+|Bottom)|Rail_(?:Bottom|Mid|Top)_[FBLR]|Post_\d+|Drawer_Center_Profile)"
    r"(?:\.\d+)?$",
    re.IGNORECASE,
)


WINDOW_NAME = re.compile(r"(?:^|[_. -])window\d*(?:$|[_. -])", re.IGNORECASE)


def cabinet_part_family(obj):
    if WINDOW_NAME.search(obj.name):
        return "窗户", obj.name
    match = PART_NAME.fullmatch(obj.name)
    if match is None:
        return None

    part = match["part"].lower()
    # 方向以柜体为准。build.py 的前后梁沿 X，左右梁沿 Y，立柱和中撑沿 Z。
    if part.startswith("rail_"):
        _, level, side = part.split("_")
        direction = "X" if side in ("f", "b") else "Y"
        return f"横梁 {level.title()} {direction}", obj.get("section", "")
    if part.startswith("post_") or part == "drawer_center_profile":
        profile = obj.get("section", "") if part.startswith("post_") else obj.get("part_no", "AOB05-2020H")
        return "型材 Z", profile
    if part.startswith("door_"):
        return "门板", obj.name
    if part.startswith("shelf_"):
        return "Cab_Shelf", ""
    if part.endswith("_face"):
        return "抽屉面", obj.name
    return "Drawer_Bottom", ""


def split_existing_cabinet_meshes(objects):
    """拆开之前共用网格的门板、窗户、抽屉面和跨组横梁。"""
    partitions = defaultdict(lambda: defaultdict(list))
    for obj in objects:
        if obj.type != "MESH":
            continue
        family = cabinet_part_family(obj)
        if not obj.is_editable or family is None:
            group = None
        elif family[0] in ("门板", "窗户", "抽屉面") or family[0].startswith("横梁 "):
            group = family
        else:
            group = None
        partitions[obj.data][group].append(obj)

    split = 0
    for mesh, groups in partitions.items():
        if len(groups) < 2:
            continue
        keep = None if None in groups else next(iter(groups))
        for group, members in groups.items():
            if group == keep:
                continue
            independent_mesh = mesh.copy()
            for obj in members:
                obj.data = independent_mesh
            split += len(members)
    return split


def mesh_signature(obj):
    mesh = obj.data
    # 比较局部坐标，保留物体的原点与朝向。1 微米网格消除 GN 的浮点尾差。
    positions = [tuple(round(axis * 1_000_000) for axis in vertex.co) for vertex in mesh.vertices]
    order = sorted(range(len(positions)), key=positions.__getitem__)
    vertex_ids = [0] * len(positions)
    for rank, index in enumerate(order):
        vertex_ids[index] = rank

    sharp = mesh.attributes.get("sharp_edge")
    edges = []
    for edge in mesh.edges:
        a, b = sorted(vertex_ids[i] for i in edge.vertices)
        edges.append((a, b, bool(sharp and sharp.data[edge.index].value)))

    faces = []
    for face in mesh.polygons:
        vertices = tuple(vertex_ids[i] for i in face.vertices)
        first = vertices.index(min(vertices))
        # 忽略布尔后的面编号及起点，保留顶点绕序、材质和光滑着色。
        faces.append((vertices[first:] + vertices[:first], face.material_index, face.use_smooth))

    return (
        tuple(positions[index] for index in order),
        tuple(sorted(edges)),
        tuple(sorted(faces)),
        tuple(mesh.materials),
        tuple((slot.link, slot.material) for slot in obj.material_slots),
    )


def link_matching_cabinet_meshes(objects, active):
    groups = defaultdict(list)
    for obj in objects:
        if obj.type != "MESH" or not obj.data.vertices or obj.data.shape_keys:
            continue
        family = cabinet_part_family(obj)
        if family is not None:
            groups[family, mesh_signature(obj)].append(obj)

    linked = Counter()
    for (family, _), matches in groups.items():
        if len(matches) < 2:
            continue
        # 优先保留有 UV 的网格，同等条件下以活动物体为样板。
        source = min(matches, key=lambda obj: (not bool(obj.data.uv_layers), obj != active, obj.name))
        for obj in matches:
            if obj.data != source.data:
                obj.data = source.data
                linked[family[0]] += 1
    return linked


COLLIDER_NAME = re.compile(r"(?:^|[_. ])collider(?:$|[_. ])", re.IGNORECASE)


def set_collider_wire_display(objects):
    changed = 0
    for obj in objects:
        # 专用碰撞体带 collider 命名；普通零件也可能带 collision_approximation。
        if obj.type == "MESH" and obj.is_editable and COLLIDER_NAME.search(obj.name) and obj.display_type != "WIRE":
            obj.display_type = "WIRE"
            changed += 1
    return changed



BATCH_KEY = "cabinet.apply_bake_queue"


def selected_collections(context):
    """一次读取大纲选择，后续修改物体选择不会影响本批次。"""
    collections = set()
    objects = set(context.selected_objects)
    for area in context.window.screen.areas:
        if area.type == "OUTLINER":
            region = next(region for region in area.regions if region.type == "WINDOW")
            with context.temp_override(area=area, region=region):
                for item in context.selected_ids:
                    if isinstance(item, bpy.types.Collection):
                        collections.add(item)
                    elif isinstance(item, bpy.types.Object):
                        objects.add(item)

    if collections:
        if len(collections) > 1:
            invalid = [c.name for c in collections if not c.get("cabinet_generated")]
            if invalid:
                raise RuntimeError("多选时请只选柜子集合，检查：" + ", ".join(invalid))
        def cabinet_order(c):
            return tuple(int(v) if i % 2 else v
                         for i, v in enumerate(re.split(r"(\d+)", c.name.casefold())))

        return sorted(collections, key=cabinet_order)
    if not collections and objects:
        matches = [collection for collection in context.scene.collection.children_recursive
                   if collection.get("cabinet_generated")
                   and all(obj.name in collection.all_objects for obj in objects)]
        if len(matches) == 1:
            return matches
    raise RuntimeError("请在大纲中选择柜子集合，或选择同一柜子的零件。")


def collection_objects(context, collection):
    scope = {collection, *collection.children_recursive}
    objects = [obj for obj in collection.all_objects
               if obj.type == "MESH" or obj.modifiers or obj.material_slots]
    for obj in objects:
        if obj.name not in context.view_layer.objects:
            raise RuntimeError(f"{obj.name} 不在当前视图层，无法应用修改器。")
        if any(owner not in scope for owner in obj.users_collection):
            raise RuntimeError(f"{obj.name} 同时链接在其它集合，请先从其它集合取消链接。")

    # 保护其它集合共用的网格，所选集合内部继续共用同一份副本。
    members = set(objects)
    data_to_edit = {obj.data for obj in objects if obj.is_editable and obj.data}
    external_data = {obj.data for obj in bpy.data.objects
                     if obj not in members and obj.data in data_to_edit}
    copies = {data: data.copy() for data in external_data}
    for obj in objects:
        if obj.is_editable and obj.data in copies:
            obj.data = copies[obj.data]
    return objects


def triangulate_cabinet_meshes(context, objects):
    """用 Blender 的面三角化命令处理每份网格一次。"""
    meshes = dict.fromkeys(obj.data for obj in objects if obj.type == "MESH")
    targets = [mesh for mesh in meshes if any(len(face.vertices) > 3 for face in mesh.polygons)]
    if not targets:
        return 0

    view_layer = context.view_layer
    previous_active = view_layer.objects.active
    previous_selection = [obj for obj in view_layer.objects if obj.select_get()]
    edit_objects = []
    try:
        for obj in previous_selection:
            obj.select_set(False)

        # 临时物体直接引用原网格数据，便于编辑隐藏零件和共用网格。
        for mesh in targets:
            if not mesh.is_editable:
                raise RuntimeError(f"{mesh.name} 的网格不可编辑，无法三角化。")
            edit_obj = bpy.data.objects.new("Cabinet Triangulation", mesh)
            edit_objects.append(edit_obj)
            context.scene.collection.objects.link(edit_obj)

        view_layer.update()
        for obj in edit_objects:
            obj.select_set(True)
        view_layer.objects.active = edit_objects[0]
        if "FINISHED" not in bpy.ops.object.mode_set(mode="EDIT"):
            raise RuntimeError("无法进入编辑模式进行面三角化。")
        try:
            bpy.ops.mesh.reveal(select=True)
            bpy.ops.mesh.select_all(action="SELECT")
            if "FINISHED" not in bpy.ops.mesh.quads_convert_to_tris():
                raise RuntimeError("Blender 面三角化命令未完成。")
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")

        pending = [mesh.name for mesh in targets if any(len(face.vertices) > 3 for face in mesh.polygons)]
        if pending:
            raise RuntimeError("仍有未三角化的网格：" + ", ".join(pending))
    finally:
        if edit_objects:
            bpy.data.batch_remove(ids=edit_objects)
        for obj in previous_selection:
            obj.select_set(True)
        view_layer.objects.active = previous_active

    return len(targets)


def apply_collection_modifiers(collection=None):
    """独立调用时只应用修改器。多选时严格检查每个集合的结果。"""
    context = bpy.context
    if bpy.app.driver_namespace.get(BATCH_KEY):
        raise RuntimeError("已有柜子批处理在运行。")
    collections = selected_collections(context) if collection is None else [collection]
    for item in collections:
        apply_one(item, strict=len(collections) > 1)


def apply_one(collection, *, strict=True):
    context = bpy.context
    if context.mode != "OBJECT":
        raise RuntimeError("请先切换到物体模式。")

    objects = collection_objects(context, collection)
    print(f"Apply Modifier · {collection.name} · {len(objects)} 个物体")
    split = split_existing_cabinet_meshes(objects)
    if split:
        print(f"已拆开 {split} 个零件的旧网格关联。")
    wire_count = set_collider_wire_display(objects)
    print(f"已将 {wire_count} 个碰撞体设为线框显示。")
    active = context.view_layer.objects.active
    applied = 0
    removed = 0
    failures = []
    ready_objects = []

    for obj in objects:
        if not obj.is_editable:
            failures.append(f"{obj.name}：物体不可编辑")
            continue

        names = [modifier.name for modifier in obj.modifiers]
        with context.temp_override(object=obj, active_object=obj):
            for name in names:
                if name not in obj.modifiers:
                    continue
                try:
                    result = bpy.ops.object.modifier_apply(
                        modifier=name,
                        single_user=True,
                    )
                except RuntimeError as exc:
                    failures.append(f"{obj.name} / {name}：{exc}")
                    break

                if "FINISHED" not in result:
                    failures.append(f"{obj.name} / {name}：应用未完成")
                    break

                applied += 1
            else:
                ready_objects.append(obj)

    # 每份网格仅处理一次。倒序移除，保留已使用槽的相对顺序和面分配。
    for mesh in dict.fromkeys(o.data for o in ready_objects if o.type == "MESH"):
        if not mesh.materials:
            continue
        used = {p.material_index for p in mesh.polygons}
        try:
            for index in reversed(range(len(mesh.materials))):
                if index not in used:
                    mesh.materials.pop(index=index)
                    removed += 1
        except RuntimeError as exc:
            failures.append(f"{mesh.name} 清理材质槽失败：{exc}")

    print(f"成功应用 {applied} 个修改器，清理 {removed} 个材质槽。")
    linked = link_matching_cabinet_meshes(ready_objects, active)
    print(f"已将 {sum(linked.values())} 个零件关联到同组网格。")
    for family, count in sorted(linked.items()):
        print(f"  {family}：{count}")
    for failure in failures:
        print(failure)
    if failures and strict:
        raise RuntimeError(f"{collection.name} 应用修改器或清理材质槽失败：{failures[0]}")
    triangulated = triangulate_cabinet_meshes(context, ready_objects)
    print(f"已对 {triangulated} 份网格执行面三角化。")
    cabinet_properties.write_cabinet_properties(collection, ready_objects, layout)


if __name__ == "__main__":
    apply_collection_modifiers()

