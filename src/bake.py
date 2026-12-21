"""柜体原生 PBR 烘焙，Blender 5.2。脚本按集合生成一套贴图。"""
from contextlib import contextmanager
from pathlib import Path
import re
import runpy
from tempfile import TemporaryDirectory
import traceback

import bpy
import numpy as np


STRUCTURE_MATERIAL = "M_steel_structure"
PART_NAME = re.compile(
    r"SM_Cab.*_(?:(?P<individual>Door_[LRS]\d*|Drawer_[LR]?\d+_Face)|"
    r"Rail_(?:Bottom|Mid|Top)_[FBLR]|Post_\d+|Drawer_Center_Profile|"
    r"Drawer_[LR]?\d+_Bottom|Shelf_(?:\d+|Bottom))(?:\.\d+)?$",
    re.IGNORECASE,
)
EXCLUDED = re.compile(
    r"_(?:Window\d*|Handle|Lock(?:_[LRS]\d*)?|Hinge_\d+(?:_Base)?|Foot_\d+|"
    r"Caster_\d+|Wheel_\d+|collider|Drawer_Slide_\d+|Drawer_Block_\d+_[LR])(?:\.\d+)?$",
    re.IGNORECASE,
)


_apply = runpy.run_path(str(Path(__file__).with_name("applymodifier.py")))
apply_collection_modifiers = _apply["apply_collection_modifiers"]
BATCH_KEY = _apply["BATCH_KEY"]
STATUS_KEY = BATCH_KEY + ".status"
READY_KEY = BATCH_KEY + ".prepared"


def is_structure(obj):
    return any(slot.material and slot.material.name == STRUCTURE_MATERIAL
               for slot in obj.material_slots)


def bake_targets(meshes):
    individual = []
    linked = {}
    for obj in sorted(meshes, key=lambda obj: obj.name):
        if EXCLUDED.search(obj.name):
            continue
        part = PART_NAME.fullmatch(obj.name)
        if is_structure(obj) or (part and part["individual"] is not None):
            individual.append(obj)
        elif part:
            # 同一份网格只选一个代表，尺寸不同或未关联的网格各选一个。
            linked.setdefault(obj.data, obj)

    individual_meshes = {obj.data for obj in individual}
    return individual + [obj for mesh, obj in linked.items() if mesh not in individual_meshes]


def keep_uv_edits_in_collection(collection, meshes, selected):
    selected_data = {obj.data for obj in selected}
    sharing = {obj for obj in meshes if obj.data in selected_data
               and not EXCLUDED.search(obj.name) and (is_structure(obj) or PART_NAME.fullmatch(obj.name))}
    scope = {collection, *collection.children_recursive}
    multicollection = [obj.name for obj in sharing
                       if any(owner not in scope for owner in obj.users_collection)]
    if multicollection:
        raise RuntimeError("这些目标同时链接在其它集合，请先从其它集合取消链接：" + ", ".join(multicollection))

    outside = {obj.data for obj in bpy.data.objects
               if obj.type == "MESH" and obj not in sharing and obj.data in selected_data}
    copies = {mesh: mesh.copy() for mesh in outside}
    for obj in sharing:
        if obj.data in copies:
            obj.data = copies[obj.data]

    # 全选的物体若仍共用 Mesh，拆开各自的 UV，避免烘焙到同一块。
    seen = set()
    for obj in selected:
        if obj.data in seen:
            obj.data = obj.data.copy()
        seen.add(obj.data)


def select_objects(context, objects):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    context.view_layer.objects.active = objects[0]


def checked(operator, label, **options):
    if not operator.poll() or "FINISHED" not in operator("EXEC_DEFAULT", **options):
        raise RuntimeError(f"{label} 未完成。")


def _uv_snapshot(objects):
    result = []
    for obj in objects:
        layer = obj.data.uv_layers.active
        uv = np.empty((len(obj.data.loops), 2), dtype=np.float32)
        layer.uv.foreach_get("vector", uv.ravel())
        result.append(uv)
    return result


def _coverage(objects, snapshot):
    area = 0.
    for obj, uv in zip(objects, snapshot):
        triangles = obj.data.loop_triangles
        idx = np.empty((len(triangles), 3), dtype=np.int32)
        triangles.foreach_get("loops", idx.ravel())
        a, b, c = uv[idx].transpose(1, 0, 2)
        u, v = b - a, c - a
        area += np.abs(u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]).sum(dtype=np.float64) / 2
    return area


def unwrap_and_pack(context, objects, *, reuse_uv=False):
    """共形展开，共用一个 0-1 区域，比较不同原生排布的有效 UV 面积。"""
    select_objects(context, objects)
    settings = context.scene.tool_settings
    sync = settings.use_uv_select_sync
    mode = tuple(settings.mesh_select_mode)
    try:
        settings.use_uv_select_sync = True
        settings.mesh_select_mode = (False, False, True)
        checked(bpy.ops.object.mode_set, "进入编辑模式", mode="EDIT")
        checked(bpy.ops.mesh.reveal, "显示所有面", select=True)
        checked(bpy.ops.mesh.select_all, "全选面", action="SELECT")
        if reuse_uv:
            # 上次已打包或用户手动排过 UV，只检查，不移动任何岛。
            checked(bpy.ops.object.mode_set, "回到物体模式", mode="OBJECT")
            snapshot = _uv_snapshot(objects)
            area = _coverage(objects, snapshot)
            if not (0 < area <= 1.00001 and all(
                    np.isfinite(a).all() and a.min() >= -1e-5 and a.max() <= 1.00001 for a in snapshot)):
                raise RuntimeError("现有 UV 无效或超出 0–1，无法继续。")
        else:
            checked(bpy.ops.uv.pin, "解除 UV 固定", clear=True)
            checked(bpy.ops.uv.unwrap, "共形展开", method="CONFORMAL", correct_aspect=False)
            checked(bpy.ops.uv.average_islands_scale, "统一纹素密度")
            best = None
            for rotation in ("CARDINAL", "ANY"):
                print("Cabinet · 原生打包", rotation, flush=True)
                checked(bpy.ops.uv.pack_islands, "原生 UV 打包", rotate=True, rotate_method=rotation,
                        scale=True, merge_overlap=False, pin=False, shape_method="CONCAVE",
                        margin_method="FRACTION", margin=16/4096, udim_source="CLOSEST_UDIM")
                checked(bpy.ops.object.mode_set, "回到物体模式", mode="OBJECT")
                snapshot = _uv_snapshot(objects)
                area = _coverage(objects, snapshot)
                print(f"Cabinet · {rotation} UV 面积 {area:.1%}", flush=True)
                if 0 < area <= 1.00001 and all(
                        np.isfinite(a).all() and a.min() >= -1e-5 and a.max() <= 1.00001 for a in snapshot):
                    if best is None or area > best[0]:
                        best = area, snapshot
                if rotation == "CARDINAL":
                    checked(bpy.ops.object.mode_set, "进入编辑模式", mode="EDIT")
            if not best:
                raise RuntimeError("没有得到有效的 0 到 1 UV 排布。")
            for obj, uv in zip(objects, best[1]):
                obj.data.uv_layers.active.uv.foreach_set("vector", uv.ravel())
                obj.data.update()
            area = best[0]
        # 不能仅靠总面积判断岛内折叠。多物体编辑模式下一起检查。
        checked(bpy.ops.object.mode_set, "进入编辑模式", mode="EDIT")
        checked(bpy.ops.mesh.select_all, "取消选择", action="DESELECT")
        checked(bpy.ops.uv.select_overlap, "检查 UV 重叠", extend=False)
        checked(bpy.ops.object.mode_set, "回到物体模式", mode="OBJECT")
        overlap = [obj.name for obj in objects if any(face.select for face in obj.data.polygons)]
        if overlap:
            raise RuntimeError("发现 UV 重叠，已停止烘焙：" + "、".join(overlap))
        checked(bpy.ops.object.mode_set, "进入编辑模式", mode="EDIT")
        checked(bpy.ops.mesh.select_all, "选择打包结果", action="SELECT")
        return area
    finally:
        if context.mode == "EDIT_MESH":
            bpy.ops.object.mode_set(mode="OBJECT")
        settings.use_uv_select_sync = sync
        settings.mesh_select_mode = mode


# 与柜子工程的 PBR 预设一致。独立于用户的渲染输出和插件偏好。
CHANNELS = (("Normal", "Normal"), ("Diffuse", "Base Color"),
            ("Metalness", "Metallic"), ("Roughness", "Roughness"))
BAKE_SIZE = 4096
SAMPLES = 50
BAKE_FOLDER = "//SimpleBake_Bakes"


def _validated_targets(context, collection):
    if context.mode != "OBJECT":
        raise RuntimeError("请先回到物体模式。")
    meshes = {o for o in collection.all_objects if o.type == "MESH"}
    objects = bake_targets(meshes)
    if not objects:
        raise RuntimeError("没有符合规则的烘焙物体。")
    for obj in objects:
        if (obj.name not in context.view_layer.objects or not obj.visible_get()
                or not obj.is_editable or not obj.data.is_editable or obj.hide_select or obj.hide_render):
            raise RuntimeError(f"{obj.name} 不可见、不可选、不可编辑或已禁用渲染。")
        if obj.modifiers or not obj.data.polygons:
            raise RuntimeError(f"{obj.name} 需要先运行 apply()。")
        if not obj.material_slots or any(s.link != "DATA" or not s.material or not s.material.node_tree
                                          for s in obj.material_slots):
            raise RuntimeError(f"{obj.name} 需要有效的网格节点材质。")
        if any(s.material.get("cabinet_atlas") for s in obj.material_slots):
            raise RuntimeError("已经合并过材质，请使用未烘焙的柜子。")
    return meshes, objects


def prepare_bake(context, collection, *, reuse_uv=False):
    meshes, objects = _validated_targets(context, collection)
    if reuse_uv and any(not obj.data.uv_layers.active for obj in objects):
        raise RuntimeError("部分零件没有 UV，请重新运行 bake()。")
    keep_uv_edits_in_collection(collection, meshes, objects)
    for obj in objects:
        layers = obj.data.uv_layers
        if not layers:
            layers.new(name="UVMap")
        layers.active.active_render = True
    unwrap_and_pack(context, objects, reuse_uv=reuse_uv)
    select_objects(context, objects)
    return objects


def _emit_input(tree, socket, channel, groups, visited):
    """在临时材质中只替换着色器叶子，保留原 Mix Shader 的系数、程序纹理与组输入。"""
    if not socket.is_linked:
        raise RuntimeError("烘焙材质存在未连接的着色器。")
    link = socket.links[0]
    node = link.from_node
    if node.type == "BSDF_PRINCIPLED":
        source = node.inputs[channel]
        emission = tree.nodes.new("ShaderNodeEmission")
        color = emission.inputs["Color"]
        if source.is_linked:
            tree.links.new(source.links[0].from_socket, color)
        elif source.type == "RGBA":
            color.default_value = source.default_value
        else:
            color.default_value = (*([source.default_value]*3), 1.0)
        tree.links.new(emission.outputs[0], socket)
        return
    if node in visited:
        return
    visited.add(node)
    if node.type == "GROUP":
        index = list(node.outputs).index(link.from_socket)
        group = node.node_tree.copy()
        groups.append(group)
        node.node_tree = group
        output = next(n for n in group.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output)
        _emit_input(group, output.inputs[index], channel, groups, visited)
    elif node.type in {"MIX_SHADER", "ADD_SHADER", "REROUTE"}:
        for inp in node.inputs:
            if inp.type == "SHADER":
                _emit_input(tree, inp, channel, groups, visited)
    else:
        raise RuntimeError(f"不支持的着色器 {node.name}，未替换原材质。")


@contextmanager
def _bake_materials(objects, channel, image):
    originals = {obj.data: tuple(obj.data.materials) for obj in objects}
    copies, groups = {}, []
    try:
        for mesh, materials in originals.items():
            for index, mat in enumerate(materials):
                if mat not in copies:
                    work = copies[mat] = mat.copy()
                    tree = work.node_tree
                    output = tree.get_output_node("CYCLES")
                    if not output:
                        raise RuntimeError(f"{mat.name} 没有材质输出节点。")
                    if channel != "Normal":
                        _emit_input(tree, output.inputs["Surface"], channel, groups, set())
                    tex = tree.nodes.new("ShaderNodeTexImage")
                    tex.image = image
                    tree.nodes.active = tex
                mesh.materials[index] = copies[mat]
        yield
    finally:
        for mesh, materials in originals.items():
            for index, mat in enumerate(materials):
                mesh.materials[index] = mat
        for mat in copies.values():
            bpy.data.materials.remove(mat)
        for group in groups:
            bpy.data.node_groups.remove(group)


def _save_png(image, channel, path):
    """仅对烘焙图进行原生合成器抗锯齿，不渲染柜子或改动工程的合成节点。"""
    scene = bpy.data.scenes.new("Cabinet AA")
    tree = bpy.data.node_groups.new("Cabinet AA", "CompositorNodeTree")
    try:
        scene.compositing_node_group = tree
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        source = tree.nodes.new("CompositorNodeImage")
        source.image = image
        aa = tree.nodes.new("CompositorNodeAntiAliasing")
        for socket, value in zip(list(aa.inputs)[1:], (1.0, 0.2, 0.25)):
            socket.default_value = value
        output = tree.nodes.new("NodeGroupOutput")
        tree.links.new(source.outputs["Image"], aa.inputs[0])
        tree.links.new(aa.outputs[0], output.inputs[0])
        scene.view_settings.view_transform = "Standard" if channel == "Base Color" else "Raw"
        render = scene.render
        render.resolution_x, render.resolution_y = image.size
        render.resolution_percentage = 100
        render.dither_intensity = 0
        render.filepath = str(path)
        settings = render.image_settings
        settings.file_format = "PNG"
        settings.color_mode = "BW" if channel in ("Roughness", "Metallic") else "RGB"
        settings.color_depth = "16" if channel == "Normal" else "8"
        settings.compression = 15
        checked(bpy.ops.render.render, "抗锯齿并保存 PNG", scene=scene.name, write_still=True)
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"未写入贴图 {path}")
    finally:
        bpy.data.scenes.remove(scene)
        bpy.data.node_groups.remove(tree)


def _atlas_material(name, paths):
    mat = bpy.data.materials.new(name + "_Baked")
    images = []
    try:
        mat.use_nodes = True
        mat["cabinet_atlas"] = True
        tree = mat.node_tree
        shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
        shader.location = (0, 300)
        tree.get_output_node("CYCLES").location = (340, 300)
        for i, channel in enumerate(("Base Color", "Metallic", "Roughness", "Normal")):
            path = paths[channel]
            image = bpy.data.images.load(str(path), check_existing=False)
            images.append(image)
            # 同盘保存为相对路径。仅在自定义输出目录跨盘时保留绝对地址。
            if path.drive.casefold() == Path(bpy.data.filepath).drive.casefold():
                image.filepath_raw = bpy.path.relpath(str(path))
            image.colorspace_settings.name = "sRGB" if channel == "Base Color" else "Non-Color"
            image.use_fake_user = False
            node = tree.nodes.new("ShaderNodeTexImage")
            node.location = (-640, 480 - 300*i)
            node.image = image
            value = node.outputs["Color"]
            if channel == "Normal":
                normal = tree.nodes.new("ShaderNodeNormalMap")
                normal.location = (-280, -420)
                normal.space = "TANGENT"
                tree.links.new(value, normal.inputs["Color"])
                value = normal.outputs["Normal"]
            tree.links.new(value, shader.inputs[channel])
        return mat
    except Exception:
        bpy.data.materials.remove(mat)
        for im in images:
            bpy.data.images.remove(im)
        raise


def _bake_passes(context, collection, objects, size, samples, message):
    """每次 yield 对应一次原生烘焙。任何通道取消都不提交未完成的材质。"""
    scene = context.scene
    name = bpy.path.clean_name(collection.name)
    folder = Path(bpy.path.abspath(BAKE_FOLDER)) / name
    folder.mkdir(parents=True, exist_ok=True)
    engine, old_samples = scene.render.engine, scene.cycles.samples
    try:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = samples
        margin = max(1, round(size * 16 / 4096))
        with TemporaryDirectory(dir=folder, prefix=".baking-") as tmp:
            paths = {}
            for label, channel in CHANNELS:
                message(f"{collection.name} · {label} · {size}px")
                image = bpy.data.images.new("Cabinet " + label, width=size, height=size,
                                            alpha=False, float_buffer=True, is_data=channel != "Base Color")
                try:
                    select_objects(context, objects)
                    with _bake_materials(objects, channel, image):
                        context.view_layer.update()
                        yield dict(type="NORMAL" if channel == "Normal" else "EMIT",
                                   normal_space="TANGENT", normal_r="POS_X", normal_g="POS_Y", normal_b="POS_Z",
                                   target="IMAGE_TEXTURES", save_mode="INTERNAL", use_clear=True,
                                   use_selected_to_active=False, use_cage=False, uv_layer="",
                                   margin=margin, margin_type="ADJACENT_FACES")
                    path = Path(tmp) / f"M_{name}_{label}.png"
                    _save_png(image, channel, path)
                    paths[channel] = path
                finally:
                    bpy.data.images.remove(image)
            # 不覆盖其它已交付柜子的贴图。四个通道始终使用同一版号。
            version = 1
            while True:
                suffix = "" if version == 1 else f"_v{version}"
                final = {key: folder / f"M_{name}{suffix}_{label}.png" for label, key in CHANNELS}
                if not any(path.exists() for path in final.values()):
                    break
                version += 1
            for key, path in paths.items():
                path.rename(final[key])
            mat = _atlas_material(collection.name, final)
            for obj in objects:
                obj.data.materials.clear()
                obj.data.materials.append(mat)
            message(f"{collection.name} · {mat.name} · {folder}")
    finally:
        scene.cycles.samples = old_samples
        scene.render.engine = engine


class _CabinetIsolation:
    """只操作当前视图层中生成的柜子，保留非柜子集合以及原来的子集合限制。"""
    def __init__(self, layer):
        self.layer = layer
        self.original = {}
        self.active = layer.active_layer_collection
        self.current = None
        self.save_error = None
        for path, node, _ in self.nodes():
            self.original[path] = (node.exclude, node.hide_viewport)

    def nodes(self):
        # 同一个集合可以有多个父级，按完整路径记录每个视图层节点。
        def walk(parent, path, owner):
            for node in parent.children:
                uid = node.collection.session_uid
                key = path + (uid,)
                cabinet = uid if node.collection.get("cabinet_generated") else owner
                if cabinet is not None:
                    yield key, node, cabinet
                yield from walk(node, key, cabinet)
        yield from walk(self.layer.layer_collection, (), None)

    def set_state(self, current):
        restoring = current is None
        found = False
        for path, node, owner in self.nodes():
            if path not in self.original:
                continue
            exclude, hidden = self.original[path]
            if not restoring:
                if path[-1] == owner:
                    exclude = owner != current
                    if not exclude:
                        found = True
                        hidden = False
                elif owner != current:
                    continue
            if node.exclude != exclude:
                node.exclude = exclude
            if node.hide_viewport != hidden:
                node.hide_viewport = hidden
        if restoring and self.active:
            try:
                self.layer.active_layer_collection = self.active
            except (ReferenceError, RuntimeError, TypeError):
                pass
        if not restoring and not found:
            raise RuntimeError("当前柜子在视图层中的位置已改变。")

    def isolate(self, uid):
        self.current = uid
        self.set_state(uid)
        self.layer.update()

    def before_save(self, *_):
        # 用户保存时恢复原视图层状态。
        if self.current is not None:
            try:
                self.set_state(None)
            except Exception as exc:
                self.save_error = str(exc)
                traceback.print_exc()

    def after_save(self, *_):
        if self.current is not None:
            try:
                self.set_state(self.current)
            except Exception as exc:
                self.save_error = str(exc)
                traceback.print_exc()

    def restore(self):
        if self.current is not None:
            self.current = None
            self.set_state(None)
            self.layer.update()


def batch_status():
    return bpy.app.driver_namespace.get(STATUS_KEY, "没有烘焙记录。")


def stop_batch():
    queue = bpy.app.driver_namespace.get(BATCH_KEY)
    if not queue:
        return False
    queue.stopping = True
    queue.message("已请求停止，当前通道结束后取消本柜。")
    return True


def _target_signature(objects):
    # 允许检查时换选其他物体或微调 UV，禁止把确认转移给其他柜子或网格。
    return tuple(sorted((o.session_uid, o.data.session_uid, len(o.data.loops),
                         o.data.uv_layers.active.name if o.data.uv_layers.active else None,
                         tuple(slot.material.session_uid for slot in o.material_slots))
                        for o in objects))


class _BakeQueue:
    def __init__(self, context, collections, size, samples, *, prepared=None):
        self.prepared = prepared
        self.window, self.layer, self.scene = context.window, context.view_layer, context.scene
        self.items = [(c.name, c.session_uid) for c in collections]
        self.size, self.samples = size, samples
        self.isolation = _CabinetIsolation(self.layer)
        self.stopping = False
        self.completed = False
        self.tick = self.update
        self.index = 0
        self.steps = self.work()
        self.handlers = (
            (bpy.app.handlers.object_bake_complete, self.complete),
            (bpy.app.handlers.object_bake_cancel, self.cancel),
            (bpy.app.handlers.save_pre, self.isolation.before_save),
            (bpy.app.handlers.save_post, self.isolation.after_save),
            (bpy.app.handlers.save_post_fail, self.isolation.after_save),
        )

    def message(self, text):
        bpy.app.driver_namespace[STATUS_KEY] = text
        print("Cabinet ·", text, flush=True)

    def complete(self, *_):
        self.completed = True

    def cancel(self, *_):
        self.stopping = True

    def collection(self, name, uid):
        c = bpy.data.collections.get(name)
        if (c is None or c.session_uid != uid or not c.get("cabinet_generated")
                or c not in self.scene.collection.children_recursive
                or sum("cabinet_tag" in o for o in c.all_objects) != 1):
            raise RuntimeError(f"{name} 必须是当前场景的一台柜子。")
        return c

    def work(self):
        context = bpy.context
        for self.index, (name, uid) in enumerate(self.items):
            c = self.collection(name, uid)
            self.message(f"[{self.index+1}/{len(self.items)}] {name}")
            self.isolation.isolate(uid)
            if len(self.items) > 1:
                if any(slot.material and slot.material.get("cabinet_atlas")
                       for obj in c.all_objects for slot in obj.material_slots):
                    raise RuntimeError(f"{name} 已经烘焙过，无法再次应用。")
                _apply["apply_one"](c)
            if self.prepared is not None:
                _, targets = _validated_targets(context, c)
                if _target_signature(targets) != self.prepared:
                    raise RuntimeError("柜子在准备后已改变，请重新运行 bake()。")
                for obj in targets:
                    obj.data.uv_layers.active.active_render = True
            else:
                targets = prepare_bake(context, c)
            yield from _bake_passes(context, c, targets, self.size, self.samples, self.message)

    def finish(self, message):
        for hooks, callback in self.handlers:
            if callback in hooks:
                hooks.remove(callback)
        bpy.app.driver_namespace.pop(BATCH_KEY, None)
        try:
            self.steps.close()
        finally:
            self.isolation.restore()
            self.message(message)

    def start(self):
        if bpy.app.driver_namespace.get(BATCH_KEY) or bpy.app.is_job_running("OBJECT_BAKE"):
            raise RuntimeError("已有柜子批处理或烘焙在运行。")
        for name, uid in self.items:
            self.collection(name, uid)
        bpy.app.driver_namespace[BATCH_KEY] = self
        self.message("原生烘焙：" + " → ".join(name for name, _ in self.items))
        if bpy.app.background:
            try:
                for options in self.steps:
                    checked(bpy.ops.object.bake, "Cycles 烘焙", **options)
            except Exception as exc:
                self.finish(f"烘焙失败：{exc}")
                raise
            self.finish(f"全部完成，共 {len(self.items)} 台。")
            return
        for hooks, callback in self.handlers:
            hooks.append(callback)
        self.completed = True
        bpy.app.timers.register(self.tick, first_interval=0.1)

    def update(self):
        # 等待原生作业真正退出，避免在 Cycles 使用依赖图时更换贴图或集合。
        if bpy.app.is_job_running("OBJECT_BAKE"):
            return 0.2
        context = bpy.context
        try:
            if self.stopping:
                self.finish("已取消，已完成的柜子保留。")
                return None
            if not self.completed:
                raise RuntimeError("Cycles 没有返回烘焙完成信号。")
            if self.isolation.save_error:
                raise RuntimeError(self.isolation.save_error)
            if (self.window not in list(context.window_manager.windows)
                    or self.window.scene != self.scene or self.window.view_layer != self.layer):
                raise RuntimeError("窗口、场景或视图层已切换。")
            area = next((a for a in self.window.screen.areas if a.type == "VIEW_3D"), None)
            if not area:
                area = next(a for a in self.window.screen.areas if a.type == "CONSOLE")
            region = next(r for r in area.regions if r.type == "WINDOW")
            with context.temp_override(window=self.window, area=area, region=region):
                options = next(self.steps, None)
                if options is None:
                    self.finish(f"全部完成，共 {len(self.items)} 台。")
                    return None
                self.completed = False
                result = bpy.ops.object.bake("INVOKE_DEFAULT", **options)
                if "FINISHED" in result:
                    self.completed = True
                elif "RUNNING_MODAL" not in result:
                    raise RuntimeError("Cycles 未能启动烘焙。")
            return 0.3
        except Exception as exc:
            self.finish(f"已停在 {self.items[self.index][0]}：{exc}")
            traceback.print_exc()
            return None


def _check_idle(context):
    if bpy.app.driver_namespace.get(BATCH_KEY) or bpy.app.is_job_running("OBJECT_BAKE"):
        raise RuntimeError("已有柜子批处理或烘焙在运行。")
    if context.mode != "OBJECT" or not bpy.data.filepath:
        raise RuntimeError("请先保存工程并回到物体模式。")


def bake_now():
    """只启动本次会话中已经准备好的柜子，保留检查后的 UV 和准备时的参数。"""
    context = bpy.context
    _check_idle(context)
    ns = bpy.app.driver_namespace
    ready = ns.get(READY_KEY)
    if ready is None:
        raise RuntimeError("没有待烘焙的柜子，请先运行 bake()。")
    scene_uid, layer_name, name, uid, signature, size, samples = ready
    if (context.scene.session_uid, context.view_layer.name) != (scene_uid, layer_name):
        raise RuntimeError("请切回准备时的场景和视图层。")
    c = bpy.data.collections.get(name)
    if not c or c.session_uid != uid or c not in context.scene.collection.children_recursive:
        raise RuntimeError("准备好的柜子已删除或改名，请重新运行 bake()。")
    _, objects = _validated_targets(context, c)
    if _target_signature(objects) != signature:
        raise RuntimeError("目标网格、材质或 UV 层已改变，请重新运行 bake()。")
    queue = _BakeQueue(context, [c], size, samples, prepared=signature)
    queue.start()
    ns.pop(READY_KEY, None)
    print(f"已启动 {name} · {size} px · {samples} 采样。")


def run(*, size=BAKE_SIZE, samples=SAMPLES, collections=None, reuse_uv=False):
    """交互单柜只准备，检查后执行 bake_now()。多柜和无头模式保持自动运行。"""
    context = bpy.context
    _check_idle(context)
    ns = bpy.app.driver_namespace
    if not isinstance(size, int) or size < 64 or not isinstance(samples, int) or samples < 1:
        raise ValueError("size 至少为 64，samples 至少为 1，均需为整数。")
    if collections is None:
        collections = _apply["selected_collections"](context)
    if not collections:
        raise RuntimeError("请先选择柜子。")
    if reuse_uv and len(collections) != 1:
        raise RuntimeError("复用现有 UV 时请只选一台柜子。")
    ns.pop(READY_KEY, None)
    if len(collections) > 1 or (bpy.app.background and not reuse_uv):
        return _BakeQueue(context, collections, size, samples).start()
    c = collections[0]
    if not c.get("cabinet_generated") or sum("cabinet_tag" in o for o in c.all_objects) != 1:
        raise RuntimeError("请选中一台生成的柜子。")
    objects = prepare_bake(context, c, reuse_uv=reuse_uv)
    ns[READY_KEY] = (context.scene.session_uid, context.view_layer.name, c.name, c.session_uid,
                     _target_signature(objects), size, samples)
    msg = (f"烘焙已准备好 · {c.name} · {len(objects)} 个烘焙对象 · {size} × {size} · {samples} 采样。"
           "检查完成后，回到物体模式，在控制台输入 bake_now() 开始烘焙。")
    ns[STATUS_KEY] = msg
    print(msg, flush=True)


if __name__ == "__main__":
    run()
