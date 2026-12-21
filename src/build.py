# -*- coding: utf-8 -*-
"""
build.py —— 几何层：把 layout 吐出来的「零件清单」在 Blender 里建出来
====================================================================


用法（两种）：
  1. Blender 里跑：   blender -b --python build.py
  2. 已打开的 Blender：在本文件所在环境里 exec，或由外部通道调用

改规格：改下面的 CAB，或用环境变量 CAB_W / CAB_D / CAB_H 覆盖。
"""
import os
import sys
from importlib import reload
from math import atan2, copysign, isfinite
from time import monotonic

import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.environ.get("CAB_LIB")
if not HERE:
    raise RuntimeError("Load build.py with runpy.run_path or set CAB_LIB to the src directory.")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

if "layout" in sys.modules:
    layout = reload(sys.modules["layout"])  # Blender 控制台重新载入时同步更新开窗规则。
else:
    import layout

# ---------------- 要建的规格 ----------------
CAB_W = float(os.environ.get("CAB_W", 0.90))
CAB_D = float(os.environ.get("CAB_D", 0.60))
CAB_H = float(os.environ.get("CAB_H", 1.80))

# ---------------- 材质表 ----------------
MATERIALS = {
    "M_Alu":             ((0.620, 0.630, 0.650, 1), 0.28, 1.00),
    "M_Steel":           ((0.310, 0.330, 0.350, 1), 0.42, 0.55),
    "M_Steel_Inner":     ((0.140, 0.150, 0.160, 1), 0.58, 0.50),
    "M_Hardware_Black":  ((0.045, 0.047, 0.050, 1), 0.36, 0.60),
    "M_Zinc":            ((0.430, 0.440, 0.450, 1), 0.50, 0.90),
    "M_Accent":          ((0.620, 0.190, 0.020, 1), 0.40, 0.20),
    "M_Rubber":          ((0.030, 0.030, 0.032, 1), 0.85, 0.00),
    "M_glass":           ((0.82, 0.92, 0.97, 1), 0.12, 0.0),
}

ROOT_PREFIX = "SM_Cab_Root"
COLLISION_APPROXIMATION = "collision_approximation"
STRUCTURE_ORIGIN = (0.0, 0.0, 0.1)
DOOR_JOINT_OPEN_DEG = 120.0
BATCH_TIMER_KEY = "warehouse_rack_set.batch_timer"

# 用户做的滑轨节点组：Mesh to Points(FACES) → 按面法向对齐 → 实例化真滑轨
# 组输入 `真实长度`（单位：毫米）用来按实际规格缩放实例
SLIDE_GN_NAME = "Geometry Nodes"
SLIDE_CARRIER_GN_NAME = "Geometry Nodes [slide]"
SLIDE_LEN_SOCKET = "真实长度"
DRAWER_BLOCK_Y_OFFSET = -0.010  # 滑块面片向抽屉面板移动 10 mm。
DRAWER_COLLIDER_GN_NAMES = {"slide_block": "Block_collider", "drawer_box": "Geometry Nodes collider"}

# 型材节点组：立柱和横梁各一个（实例化不同截面模型）
# 查找顺序：重建前记住的 → 按实例源模型名自动识别 → 这里的兜底名
PROFILE_GN_NAMES = {"post": "Geometry Nodes.001", "rail": "Geometry Nodes.002"}
PROFILE_GN_FALLBACK = {"post": "GN_Profile_Post", "rail": "GN_Profile_Rail"}
PROFILE_SECTION_HINT = {"post": "J4040GB", "rail": "J4040T"}
PROFILE_CAP_GN_NAME = "Geometry Nodes.010"
LEGACY_POST_SECTION = "AOB05-J4040R"  # 仅用于识别旧柜的立柱节点组模板。

# 优先按组名定位拉手节点组，兼容旧文件中的其他组名。
HANDLE_GN_NAMES = {"Drawer": "GN_Handle_XAN61", "Door": "Geometry Nodes.004"}
#   抽屉拉手 → 「手柄L」；门拉手 → 「门把手L」
HANDLE_GN_SOCKET = {"Drawer": "手柄L", "Door": "门把手L"}
HANDLE_DIR_SOCKET = "handle_dir"
DOOR_HANDLE_VARIANT_SOCKET = "拉手版本"
HANDLE_GN_FALLBACK = "GN_Handle_XAN61"

# 脚杯的两个组输入均使用毫米。
FOOT_GN_NAME = "foot"
FOOT_GN_INPUTS = {"宽度D": "D_mm", "长度L": "L_mm"}

DRAWER_BOX_GN_NAME = "Geometry Nodes.003"
DRAWER_BOX_HEIGHT_SOCKET = "侧高h"  # 毫米，由节点组换算为米。

PANEL_GN_NAME = "Geometry Nodes.006"
CABINET_PANEL_GN = "Geometry panel"
PANEL_GN_SOURCES = {"door": "door_face", "shelf": "Structure", "drawer_face": "Face", "drawer_box": "box"}
DOOR_GLASS_GN_NAME = "Geometry Nodes glass"
DOOR_WINDOW_GN_NAME = "geometrynode_window"
DOOR_SMOOTH_GN_NAME = "Smooth by Angle"

LOCK_GN_NAME = "Geometry Nodes.008"
CASTER_GN_NAME = "Geometry Nodes.011"
CASTER_X_INSET = 0.00001  # 脚轮沿 X 向柜体中线收 0.01 mm（以米计）。

HINGE_DIR_SOCKET = "hinge_dir"
HINGE_DIR_GROUP = "GN_Hinge_Direction"
HINGE_BASE_GROUP = "GN_Hinge_SM"
HINGE_PLACEHOLDER_GROUP = "GN_Hinge_Placeholder"

# 重建时用来记住「谁原来挂的哪个节点组」，避免用户手挂的 GN 被冲掉
_GN_MEMORY = {}


def _remember_gn(ob):
    direction_nodes = {"NodeGroupInput", "NodeGroupOutput", "ShaderNodeCombineXYZ", "GeometryNodeTransform"}
    for m in ob.modifiers:
        if m.type != "NODES" or not m.node_group:
            continue
        group = m.node_group
        # 纯方向组可随建模补回；用户接进合页几何后的组按原物体保留。
        if (group.name in (HINGE_DIR_GROUP, HINGE_PLACEHOLDER_GROUP)
                and {node.bl_idname for node in group.nodes} == direction_nodes):
            continue
        _GN_MEMORY[ob.name] = group.name
        return


def _named_geometry_group(*names):
    for name in names:
        group = bpy.data.node_groups.get(name) if name else None
        if group is not None and group.bl_idname == "GeometryNodeTree":
            return group
    return None


def _keep_geometry_groups(objects):
    pending = [m.node_group for ob in objects for m in ob.modifiers
               if m.type == "NODES" and m.node_group is not None]
    visited = set()
    while pending:
        group = pending.pop()
        if group in visited:
            continue
        visited.add(group)
        if group.library is None:
            group.use_fake_user = True
        pending.extend(node.node_tree for node in group.nodes
                       if node.type == "GROUP" and node.node_tree is not None
                       and node.node_tree.bl_idname == "GeometryNodeTree")


def _find_profile_gn(role):
    """按「节点组里的 Object Info 实例源是哪个截面」来认组，不怕改名。"""
    preferred = _named_geometry_group(PROFILE_GN_NAMES.get(role), PROFILE_GN_FALLBACK.get(role))
    if preferred is not None:
        return preferred
    hint = PROFILE_SECTION_HINT.get(role)
    if hint is None:
        return None
    for ng in bpy.data.node_groups:
        for n in ng.nodes:
            if n.bl_idname == "GeometryNodeObjectInfo":
                src = n.inputs["Object"].default_value
                if src and src.name and hint in src.name:
                    return ng
    return None


def _object_source_inputs(group, section):
    """找出节点组中使用指定零件源网格的物体输入。"""
    sockets = []
    for node in group.nodes:
        if node.bl_idname != "GeometryNodeObjectInfo" or not node.outputs["Geometry"].is_linked:
            continue
        socket = node.inputs["Object"]
        source = socket.default_value
        if (not socket.is_linked and source and source.type == "MESH"
                and (source.name == section or source.name.startswith(section + "."))):
            sockets.append(socket)
    return sockets


def _post_profile_group(name, section, created):
    """优先使用 GB 节点组，或用 GB 截面替换旧节点组副本中的立柱源。"""
    preferred = _named_geometry_group(PROFILE_GN_NAMES["post"])
    remembered = _named_geometry_group(_GN_MEMORY.get(name))
    fallback = _named_geometry_group(PROFILE_GN_FALLBACK["post"])
    groups = [group for group in (preferred, remembered, fallback, *bpy.data.node_groups)
              if group and group.bl_idname == "GeometryNodeTree"]
    for group in groups:
        if _object_source_inputs(group, section) and not _object_source_inputs(group, LEGACY_POST_SECTION):
            return group

    source = bpy.data.objects.get(section)
    if not source or source.type != "MESH":
        return None
    # 原立柱节点按 1 mm 长的局部截面沿 Z 缩放到目标长度。
    # 只将按该尺寸准备的 GB 截面直接接入旧组。
    lo, hi = source.bound_box[0], source.bound_box[6]
    if any(abs(hi[i] - lo[i] - size) > 0.0001 for i, size in enumerate((0.04, 0.04, 0.001))):
        return None
    for template in groups:
        if _object_source_inputs(template, LEGACY_POST_SECTION):
            group = template.copy()
            created.append(group)
            for socket in _object_source_inputs(group, LEGACY_POST_SECTION):
                socket.default_value = source
            return group
    return None


def _find_handle_gn(which, sock_name):
    preferred = _named_geometry_group(HANDLE_GN_NAMES[which])
    if preferred is not None:
        return preferred
    for ng in bpy.data.node_groups:
        for it in ng.interface.items_tree:
            if (getattr(it, "item_type", "") == "SOCKET"
                    and getattr(it, "in_out", "") == "INPUT"
                    and it.name == sock_name):
                return ng
    return _named_geometry_group(HANDLE_GN_FALLBACK)


def _attach_gn(ob, candidates=(), *, preferred=None):
    """按首选、重建前使用的组、候选名的顺序挂接节点组。"""
    names = (preferred, _GN_MEMORY.get(ob.name), *candidates)
    ng = _named_geometry_group(*names)
    role = ob.get("gn_role", "")
    if ng is None and role.startswith("profile_"):
        ng = _find_profile_gn(role.removeprefix("profile_"))
    if ng is None:
        return None
    md = ob.modifiers.new(ng.name, "NODES")
    md.node_group = ng
    return ng


def _attach_lock_gn(ob, part_no):
    groups = bpy.data.node_groups
    preferred = _named_geometry_group(LOCK_GN_NAME)
    if (preferred and preferred.bl_idname == "GeometryNodeTree"
            and _object_source_inputs(preferred, part_no)):
        _attach_gn(ob, preferred=preferred.name)
        return
    match = next((group.name for group in groups
                  if group.bl_idname == "GeometryNodeTree" and _object_source_inputs(group, part_no)), None)
    _attach_gn(ob, (match,))


def _caster_group_matches(group, collection):
    if not group or group.bl_idname != "GeometryNodeTree":
        return False
    for node in group.nodes:
        if node.bl_idname != "GeometryNodeCollectionInfo" or not node.outputs["Instances"].is_linked:
            continue
        socket = node.inputs["Collection"]
        if not socket.is_linked:
            if socket.default_value == collection:
                return True
            continue
        switch = socket.links[0].from_node
        if switch.bl_idname == "GeometryNodeIndexSwitch" and any(
                item.type == "COLLECTION" and not item.is_linked and item.default_value == collection
                for item in switch.inputs):
            return True
    return False


def _attach_caster_gn(ob, part_no):
    collection = bpy.data.collections.get(part_no)
    if collection is None:
        return
    groups = bpy.data.node_groups
    remembered = groups.get(_GN_MEMORY.get(ob.name, ""))
    for group in (_named_geometry_group(CASTER_GN_NAME), remembered, *groups):
        if _caster_group_matches(group, collection):
            return _attach_gn(ob, preferred=group.name)
    return None


def _mat(name):
    m = bpy.data.materials.get(name)
    if m:
        return m
    rgb, rough, metal = MATERIALS.get(name, MATERIALS["M_Steel"])
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    if b:
        b.inputs["Base Color"].default_value = rgb
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        if name == "M_glass":
            b.inputs["Transmission Weight"].default_value = 1.0
    m.diffuse_color = rgb
    return m


def _remove_cabinets(objects):
    """删除柜体，并清理属于程序且已经腾空的尺寸集合。"""
    collections = {coll for obj in objects for coll in obj.users_collection
                   if coll.get("cabinet_generated")}
    bpy.data.batch_remove(ids=objects)
    empty = [coll for coll in collections if not coll.objects and not coll.children]
    if empty:
        bpy.data.batch_remove(ids=empty)


def _cabinet_objects(tag=None):
    """按当前场景的柜体根节点查找生成的装配。"""
    objects = []
    for root in bpy.context.scene.objects:
        if root.type != "EMPTY" or root.parent is not None:
            continue
        root_tag = root.get("cabinet_tag")
        if root_tag is None:
            # 兼容此前生成、还没有记录 cabinet_tag 的柜体。
            if not root.name.startswith(ROOT_PREFIX):
                continue
            root_tag = root.name[len(ROOT_PREFIX):]
            prefix = (f"SM_Cab{root_tag}_", f"ART_Cab{root_tag}_")
            if not (any(coll.name == "CAB_FRAME" for coll in root.users_collection)
                    or any(child.name.startswith(prefix) for child in root.children)):
                continue
        if tag is None or root_tag == tag:
            objects.extend((root, *root.children_recursive))
    return objects


def _store_direction(ob, name, direction):
    attributes = ob.data.attributes
    attr = attributes.get(name) or attributes.new(name, "FLOAT", "POINT")
    for value in attr.data:
        value.value = direction
    ob[name] = direction


def _set_handle_direction(ob, direction):
    """左门 +1、右门 −1。方向写入网格属性，并交给节点组或物体变换。"""
    direction = float(direction)
    _store_direction(ob, HANDLE_DIR_SOCKET, direction)

    # 节点组有同名 Float 输入时，由节点组负责镜像。
    modifier = next((m for m in ob.modifiers if m.type == "NODES" and m.node_group), None)
    if modifier:
        for socket in modifier.node_group.interface.items_tree:
            if (getattr(socket, "in_out", None) == "INPUT"
                    and socket.name == HANDLE_DIR_SOCKET
                    and socket.socket_type == "NodeSocketFloat"):
                if _set_mod_input(modifier, socket.identifier, direction) in ("idprop", "interface"):
                    ob.scale.x = 1.0
                    return

    # 普通节点组使用左门几何；右门在把手自己的原点沿局部 X 镜像。
    ob.scale.x = direction


def _new_object(name, data, coll, created):
    ob = bpy.data.objects.new(name, data)
    created.append(ob)
    coll.objects.link(ob)
    return ob


def _box(pid, size, pos, mat_name, coll, created, *, origin_y=None, origin_z=None):
    """建占位盒。pos 是网格中心，可另设物体原点的 Y 和 Z 坐标。"""
    sx, sy, sz = [max(v, 0.0005) for v in size]
    origin_y = pos[1] if origin_y is None else origin_y
    origin_z = pos[2] if origin_z is None else origin_z
    center_y = pos[1] - origin_y
    center_z = pos[2] - origin_z
    front, back = center_y - sy / 2, center_y + sy / 2
    top, bottom = center_z + sz / 2, center_z - sz / 2
    me = bpy.data.meshes.new(pid)
    created.append(me)
    verts = [(sx / 2, back, top), (-sx / 2, back, top),
             (-sx / 2, front, top), (sx / 2, front, top),
             (sx / 2, back, bottom), (-sx / 2, back, bottom),
             (-sx / 2, front, bottom), (sx / 2, front, bottom)]
    faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1),
             (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    me.from_pydata(verts, [], faces)
    me.validate()
    me.update()
    ob = _new_object(pid, me, coll, created)
    ob.location = Vector((pos[0], origin_y, origin_z))
    ob.data.materials.append(_mat(mat_name))
    return ob


def _build_window_face(part, material_name, coll, created):
    width, _, height = part["size"]
    half_w, half_h = width / 2, height / 2
    vertices = [(-half_w, 0.0, -half_h), (half_w, 0.0, -half_h),
                (half_w, 0.0, half_h), (-half_w, 0.0, half_h)]
    mesh = bpy.data.meshes.new(part["id"])
    created.append(mesh)
    mesh.from_pydata(vertices, [], [(0, 1, 2, 3)])
    mesh.update()
    ob = _new_object(part["id"], mesh, coll, created)
    ob.location = part["pos"]
    mesh.materials.append(_mat(material_name))

    group = _named_geometry_group(DOOR_WINDOW_GN_NAME)
    socket = _panel_object_socket(group)
    if socket is not None and socket.default_value is not None:
        _set_panel_objects(ob, group, ((socket, socket.default_value),))
    return ob


def _empty(name, pos, coll, created):
    ob = _new_object(name, None, coll, created)
    ob.empty_display_type = "ARROWS"
    ob.empty_display_size = 0.05
    ob.location = Vector(pos)
    return ob


def _reparent(child, parent):
    """换父级但保持世界位置不变。

    ★ 必须先 view_layer.update()，否则新建父物体的 matrix_world 还是单位阵，
      matrix_parent_inverse 会算成单位阵 → 子物体被父级偏移多叠一次 → 全散架。
    """
    bpy.context.view_layer.update()
    world = child.matrix_world.copy()
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()
    child.matrix_world = world


def _slide_faces(name, parts, side, coll, created):
    """每侧共用一个载体，每根滑轨使用一个面。"""
    verts, faces = [], []
    for part in parts:
        _, length, height = part["size"]
        cx, cy, cz = part["pos"]
        first = len(verts)
        verts.extend([(cx, cy - length / 2, cz - height / 2),
                      (cx, cy + length / 2, cz - height / 2),
                      (cx, cy + length / 2, cz + height / 2),
                      (cx, cy - length / 2, cz + height / 2)])
        # 左侧法向为 −X，右侧为 +X。
        quad = tuple(range(first, first + 4))
        faces.append(quad[::-1] if side == "L" else quad)
    me = bpy.data.meshes.new(name)
    created.append(me)
    me.from_pydata(verts, [], faces)
    me.validate()
    me.update()
    ob = _new_object(name, me, coll, created)
    ob.data.materials.append(_mat("M_Zinc"))
    return ob


def _set_mod_input(md, ident, value):
    """给 GN 修改器的组输入赋值。

    Blender 4.x：md[identifier] = value
    Blender 5.x：md.properties.inputs.<identifier>.value = value（旧写法会报
                 'id properties not supported for this type'）
    ★ 赋值后必须 update_tag()，否则依赖图不会重算（实测：不 tag 时第二次改值无效）。
    """
    how = None
    try:
        md[ident] = value
        how = "idprop"
    except Exception:
        try:
            getattr(md.properties.inputs, ident).value = value
            how = "interface"
        except Exception as e:
            return f"fail:{e}"
    try:
        md.id_data.update_tag()
    except Exception:
        pass
    return how


def _set_gn_material(modifier, material_name):
    material = bpy.data.materials.get(material_name)
    socket = next((item for item in modifier.node_group.interface.items_tree
                   if item.item_type == "SOCKET" and item.in_out == "INPUT"
                   and item.socket_type == "NodeSocketMaterial" and item.name == "Material"), None)
    if material is not None and socket is not None:
        result = _set_mod_input(modifier, socket.identifier, material)
        if result not in ("idprop", "interface"):
            raise RuntimeError(f"{modifier.id_data.name} 的 {socket.name} 写入失败：{result}")


def _set_foot_inputs(ob, meta):
    """沿用用户的脚杯节点组，为这只脚杯写入选型尺寸。"""
    group = _named_geometry_group(FOOT_GN_NAME)
    if not group or group.bl_idname != "GeometryNodeTree":
        return
    sockets = {it.name: it.identifier for it in group.interface.items_tree
               if it.item_type == "SOCKET" and it.in_out == "INPUT"
               and it.socket_type == "NodeSocketFloat"}
    if not FOOT_GN_INPUTS.keys() <= sockets.keys():
        return

    modifier = next((m for m in ob.modifiers if m.type == "NODES" and m.node_group == group), None)
    if modifier is None:
        modifier = ob.modifiers.new(group.name, "NODES")
        modifier.node_group = group
    for name, key in FOOT_GN_INPUTS.items():
        result = _set_mod_input(modifier, sockets[name], float(meta[key]))
        if result not in ("idprop", "interface"):
            raise RuntimeError(f"{ob.name} 的 {name} 输入写入失败：{result}")
    return modifier


def _panel_object_sockets(group):
    if group is None or group.bl_idname != "GeometryNodeTree":
        return ()
    return tuple(item for item in group.interface.items_tree if item.item_type == "SOCKET"
                 and item.in_out == "INPUT" and item.socket_type == "NodeSocketObject"
                 and item.name == "Object")


def _panel_object_socket(group):
    return next(iter(_panel_object_sockets(group)), None)


def _door_glass_sockets(group):
    # 两个端口都叫 Object。用组接口引用的样件区分窗片和面板。
    sockets = _panel_object_sockets(group)
    if group is not None and group.name == DOOR_GLASS_GN_NAME and len(sockets) == 2:
        # 这个节点组约定依次为门板、窗片，默认对象可由用户替换。
        return sockets
    pane = next((item for item in sockets if getattr(item.default_value, "name", None) == "glass"), None)
    panel = next((item for item in sockets if getattr(item.default_value, "name", None) in
                  (PANEL_GN_SOURCES["shelf"], PANEL_GN_SOURCES["door"])), None)
    return (panel, pane) if panel is not None and pane is not None else ()


def _set_panel_objects(ob, group, connections):
    modifier = ob.modifiers.new(group.name, "NODES")
    modifier.node_group = group
    for socket, source in connections:
        result = _set_mod_input(modifier, socket.identifier, source)
        if result not in ("idprop", "interface"):
            raise RuntimeError(f"{ob.name} 的 {socket.identifier} 输入写入失败：{result}")
    return modifier


def _scaled_panel_source(source, scale, panel_sources, created):
    key = (source, scale)
    if key not in panel_sources:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        mesh = bpy.data.meshes.new_from_object(source.evaluated_get(depsgraph),
                                              preserve_all_data_layers=True, depsgraph=depsgraph)
        created.append(mesh)
        mesh.transform(Matrix.Scale(scale, 4))
        mesh.update()
        # 样件只由修改器通过 Object 端口引用，无需链接到柜体集合。
        variant = bpy.data.objects.new(f"{source.name} {scale:.0%}", mesh)
        created.append(variant)
        panel_sources[key] = variant
    return panel_sources[key]


def _build_cabinet_panel(part, material_name, coll, created, warnings, panel_sources):
    role = part["meta"]["role"]
    size = part["size"]
    rotation = (0.0, 0.0, 0.0)
    # 局部 XY 是板面，局部 +Z 是正面。竖板的局部 +Y 始终朝上。
    if role in ("side", "divider"):
        direction = -1 if part["id"].endswith("_Left") else 1
        axes = ((0, direction, 0), (0, 0, 1), (direction, 0, 0))
        rotation = Matrix(axes).transposed().to_euler()
        size = (size[1], size[2], size[0])
    elif role == "back":
        axes = ((-1, 0, 0), (0, 0, 1), (0, 1, 0))
        rotation = Matrix(axes).transposed().to_euler()
        size = (size[0], size[2], size[1])

    ob = _box(part["id"], size, part["pos"], material_name, coll, created)
    ob.rotation_euler = rotation
    group = _named_geometry_group(CABINET_PANEL_GN)
    socket = _panel_object_socket(group)
    source = socket.default_value if socket is not None else None
    if role == "shelf" and material_name != "M_steel_structure":
        # 普通层板沿用内板样件材质，Shelf_Bottom 使用柜身样件。
        shelf_source = bpy.data.objects.get(PANEL_GN_SOURCES["shelf"])
        if shelf_source is not None and shelf_source.type == "MESH":
            source = shelf_source
    if socket is None or source is None or source.type != "MESH":
        warning = f"{CABINET_PANEL_GN} 缺少 Object 输入或网格样件，板件保留占位网格。"
        if warning not in warnings:
            warnings.append(warning)
        return ob

    panel_scale = part["meta"].get("panel_scale", 1.0)
    if panel_scale != 1.0:
        # Geometry panel 会匹配 XY 尺寸，Z 厚度直接取样件。
        source = _scaled_panel_source(source, panel_scale, panel_sources, created)
    _set_panel_objects(ob, group, ((socket, source),))
    return ob


def _attach_panel_gn(ob, role, window=None):
    groups = bpy.data.node_groups
    previous = groups.get(_GN_MEMORY.get(ob.name, ""))
    source = bpy.data.objects.get(PANEL_GN_SOURCES[role])
    if role == "door" and source is not None and source.type == "MESH":
        for group in (_named_geometry_group(DOOR_GLASS_GN_NAME), previous, *groups):
            sockets = _door_glass_sockets(group)
            if sockets:
                # 第二个 Object 始终显式绑定本门窗片；无窗时清空，避免使用模板默认玻璃。
                _set_panel_objects(ob, group, zip(sockets, (source, window)))
                return group

    preferred = _named_geometry_group(PANEL_GN_NAME)
    socket = _panel_object_socket(preferred)
    if source is not None and source.type == "MESH" and socket is not None and not _door_glass_sockets(preferred):
        _set_panel_objects(ob, preferred, ((socket, source),))
        return preferred

    # 带窗面板模板只用于门板。
    if _door_glass_sockets(previous):
        previous = None
    if previous is not None and _panel_object_socket(previous) is None:
        if role == "drawer_box":
            previous = None  # 旧侧高组由 _set_drawer_box_height 处理。
        else:
            return _attach_gn(ob)
    if source is None or source.type != "MESH":
        return
    group = previous
    if _panel_object_socket(group) is None or _door_glass_sockets(group):
        group = next((g for g in groups if (item := _panel_object_socket(g))
                      and getattr(item.default_value, "name", None) == PANEL_GN_SOURCES["shelf"]
                      and not _door_glass_sockets(g)), None)
    if group is not None:
        _set_panel_objects(ob, group, ((_panel_object_socket(group), source),))
    return group


def _attach_door_smoothing(ob):
    group = _named_geometry_group(DOOR_SMOOTH_GN_NAME)
    if group is not None and group.bl_idname == "GeometryNodeTree":
        modifier = ob.modifiers.new(group.name, "NODES")
        modifier.node_group = group


def _attach_weighted_normals(ob):
    modifier = ob.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    modifier.keep_sharp = True
    modifier.use_face_influence = True


def _set_drawer_box_height(ob, height_mm):
    group = _named_geometry_group(DRAWER_BOX_GN_NAME)
    if not group or group.bl_idname != "GeometryNodeTree":
        return
    socket = next((item for item in group.interface.items_tree if item.item_type == "SOCKET"
                   and item.in_out == "INPUT" and item.socket_type == "NodeSocketFloat"
                   and item.name == DRAWER_BOX_HEIGHT_SOCKET), None)
    if socket is None:
        return

    modifier = ob.modifiers.new(group.name, "NODES")
    modifier.node_group = group
    result = _set_mod_input(modifier, socket.identifier, float(height_mm))
    if result not in ("idprop", "interface"):
        raise RuntimeError(f"{ob.name} 的 {DRAWER_BOX_HEIGHT_SOCKET} 写入失败：{result}")


def _hinge_direction_socket(group):
    return next((it for it in group.interface.items_tree if it.item_type == "SOCKET"
                 and it.in_out == "INPUT" and it.name == HINGE_DIR_SOCKET
                 and it.socket_type == "NodeSocketFloat"), None)


def _hinge_direction_group(created):
    name = HINGE_DIR_GROUP
    group = bpy.data.node_groups.get(name)
    if group is not None and any(node.bl_idname in ("GeometryNodeObjectInfo", "GeometryNodeCollectionInfo")
                                 for node in group.nodes):
        name = HINGE_PLACEHOLDER_GROUP
        group = bpy.data.node_groups.get(name)
    if group is not None:
        return group

    group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    created.append(group)
    group.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    group.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    direction = group.interface.new_socket(name=HINGE_DIR_SOCKET, in_out="INPUT", socket_type="NodeSocketFloat")
    direction.default_value = 1.0

    inputs = group.nodes.new("NodeGroupInput")
    scale = group.nodes.new("ShaderNodeCombineXYZ")
    transform = group.nodes.new("GeometryNodeTransform")
    output = group.nodes.new("NodeGroupOutput")
    inputs.location = (-400, 0)
    scale.location = (-190, -145)
    transform.location = (0, 0)
    output.location = (240, 0)
    scale.inputs["Y"].default_value = 1.0
    scale.inputs["Z"].default_value = 1.0
    group.links.new(inputs.outputs[HINGE_DIR_SOCKET], scale.inputs["X"])
    group.links.new(scale.outputs["Vector"], transform.inputs["Scale"])
    group.links.new(inputs.outputs["Geometry"], transform.inputs["Geometry"])
    group.links.new(transform.outputs["Geometry"], output.inputs["Geometry"])
    return group


def _set_hinge_direction(ob, meta, created):
    direction = float(meta["side"])
    _store_direction(ob, HINGE_DIR_SOCKET, direction)

    # 同一节点组通过 Object 输入切换转子 002 和基座 001。
    part_no = meta["part_no"]
    is_base = meta["role"] == "hinge_base"
    source_suffix, other_suffix = ("001", "002") if is_base else ("002", "001")
    source_name = f"{part_no}-{source_suffix}"
    shared = _named_geometry_group(HINGE_DIR_GROUP)
    object_socket = _panel_object_socket(shared)
    if object_socket is not None and _hinge_direction_socket(shared) is not None:
        source = bpy.data.objects.get(source_name)
        if source is None or source.type != "MESH":
            raise RuntimeError(f"{ob.name} 缺少合页样件 {source_name}")
        authored = shared
        modifier = _set_panel_objects(ob, shared, ((object_socket, source),))
    else:
        # 兼容旧场景里直接在 Object Info 指定转子和基座样件的节点组。
        name = HINGE_BASE_GROUP if is_base else HINGE_DIR_GROUP
        preferred = _named_geometry_group(name)
        authored_name = next((group.name for group in (preferred, *bpy.data.node_groups)
                              if group is not None and group.bl_idname == "GeometryNodeTree"
                              and _object_source_inputs(group, source_name)
                              and not _object_source_inputs(group, f"{part_no}-{other_suffix}")), None)
        if authored_name is None and is_base and shared is not None:
            if _hinge_direction_socket(shared) is not None and _object_source_inputs(shared, f"{part_no}-002"):
                authored_name = name = shared.name
        authored = _attach_gn(ob, (authored_name,), preferred=name if authored_name == name else None)
        modifier = ob.modifiers[-1] if authored else None

    socket = _hinge_direction_socket(authored) if authored else None
    if socket is None:
        group = _hinge_direction_group(created)
        socket = _hinge_direction_socket(group)
        if socket is None:
            raise RuntimeError(f"{group.name} 缺少 {HINGE_DIR_SOCKET} 浮点输入")
        modifier = ob.modifiers.new(group.name, "NODES")
        modifier.node_group = group

    _set_gn_material(modifier, "M_plastic_2")
    result = _set_mod_input(modifier, socket.identifier, direction)
    if result not in ("idprop", "interface"):
        raise RuntimeError(f"{ob.name} 的 {HINGE_DIR_SOCKET} 写入失败：{result}")


def _slide_source_inputs(group):
    return [node.inputs["Object"] for node in group.nodes
            if node.bl_idname == "GeometryNodeObjectInfo"
            and not node.inputs["Object"].is_linked
            and node.inputs["Object"].default_value
            and node.inputs["Object"].default_value.name in {"slide", "block"}]


def _slide_component_group(group, component, created):
    """复用现有滑轨节点逻辑，必要时复制一份并切换到对应源网格。"""
    source = bpy.data.objects.get(component)
    inputs = _slide_source_inputs(group)
    if not source or not inputs:
        return (group if component == "slide" else None), False
    split = bool(bpy.data.objects.get("slide") and bpy.data.objects.get("block"))
    if all(sock.default_value == source for sock in inputs):
        return group, split

    name = f"{group.name} [{component}]"
    variant = bpy.data.node_groups.get(name)
    if variant:
        variant_inputs = _slide_source_inputs(variant)
        if variant_inputs and all(sock.default_value == source for sock in variant_inputs):
            return variant, split
    variant = group.copy()
    created.append(variant)
    variant.name = name
    for sock in _slide_source_inputs(variant):
        sock.default_value = source
    return variant, split


def _build_slide_carrier(name, parts, parent, coll, created, component, candidates,
                         *, origin=(0.0, 0.0, 0.0)):
    preferred = SLIDE_CARRIER_GN_NAME if component == "slide" else SLIDE_GN_NAME
    group = _named_geometry_group(preferred, _GN_MEMORY.get(name), *candidates)
    split = False
    if group:
        group, split = _slide_component_group(group, component, created)
    side = parts[0]["meta"]["side"]
    # 分拆源模型的局部 +X 是滑块侧；让它指向抽屉内侧。
    face_side = {"L": "R", "R": "L"}[side] if split else side
    ob = _slide_faces(name, parts, face_side, coll, created)
    ob.location = origin
    ob["gn_role"] = "slide_faces" if component == "slide" else "slide_block"
    ob["face_count"] = len(parts)
    _reparent(ob, parent)

    if group:
        md = ob.modifiers.new(group.name, "NODES")
        md.node_group = group
        key = next((it.identifier for it in group.interface.items_tree
                    if getattr(it, "in_out", "") == "INPUT" and it.name == SLIDE_LEN_SOCKET), None)
        if key:
            real_mm = round(parts[0]["size"][1] * 1000.0, 1)
            how = _set_mod_input(md, key, real_mm)
            ob["slide_len_mm"] = real_mm
            ob["slide_len_api"] = how
    return ob


def _build_slide_group(side, parts, root, tag, coll, created):
    number = 1 if side == "L" else 2
    name = f"SM_Cab{tag}_Drawer_Slide_{number}"
    previous_groups = [_GN_MEMORY.get(part["id"]) for part in parts]
    legacy_name = f"SM_Cab{tag}_Drawer_#_Slide_{side}"
    candidates = (*previous_groups, _GN_MEMORY.get(legacy_name), SLIDE_GN_NAME)
    return _build_slide_carrier(name, parts, root, coll, created, "slide", candidates)


def _build_slide_block(part, pivot, tag, coll, created):
    side = part["meta"]["side"]
    number = 1 if side == "L" else 2
    slide_name = f"SM_Cab{tag}_Drawer_Slide_{number}"
    legacy_name = f"SM_Cab{tag}_Drawer_#_Slide_{side}"
    candidates = (SLIDE_GN_NAME, _GN_MEMORY.get(slide_name), _GN_MEMORY.get(legacy_name))
    x, y, z = part["pos"]
    origin = (x, y + DRAWER_BLOCK_Y_OFFSET, z)
    # 基础面片在物体局部坐标中对称分布，原点位于其包围盒中心。
    local_part = {**part, "pos": (0.0, 0.0, 0.0)}
    return _build_slide_carrier(part["id"], [local_part], pivot, coll, created, "block", candidates,
                                origin=origin)


def _build_drawer_collider(source, part, coll, created, warnings):
    """复用抽屉部件的基础网格和变换，挂上对应碰撞节点组。"""
    role = part["meta"]["role"]
    group_name = DRAWER_COLLIDER_GN_NAMES[role]
    group = _named_geometry_group(group_name)
    if group is None:
        warning = f"缺少 {group_name} 节点组，跳过对应抽屉碰撞体。"
        if warning not in warnings:
            warnings.append(warning)
        return None

    socket = None
    if role == "slide_block":
        socket = next((item for item in group.interface.items_tree
                       if item.item_type == "SOCKET" and item.in_out == "INPUT"
                       and item.name == SLIDE_LEN_SOCKET and item.socket_type == "NodeSocketFloat"), None)
        if socket is None:
            warning = f"{group.name} 缺少 {SLIDE_LEN_SOCKET} 浮点输入，跳过滑块碰撞体。"
            if warning not in warnings:
                warnings.append(warning)
            return None

    name = f"{source.name}_collider"
    mesh = source.data.copy()
    created.append(mesh)
    mesh.name = name
    mesh.materials.clear()
    collider = _new_object(name, mesh, coll, created)
    collider.display_type = "WIRE"
    collider.parent = source.parent
    collider.matrix_parent_inverse = source.matrix_parent_inverse.copy()
    collider.matrix_basis = source.matrix_basis.copy()
    collider[COLLISION_APPROXIMATION] = "convexDecomposition"

    modifier = collider.modifiers.new(group.name, "NODES")
    modifier.node_group = group
    if socket is not None:
        length_mm = round(part["size"][1] * 1000.0, 1)
        result = _set_mod_input(modifier, socket.identifier, length_mm)
        if result not in ("idprop", "interface"):
            raise RuntimeError(f"{collider.name} 的 {socket.name} 写入失败：{result}")
    return collider


def _faces_from_profiles(name, plist, coll, mat, created):
    """把一组型材零件做成「一根一个面」的网格片体。

    每个面：法向 = 零件局部 +X（截面特征面朝向）
            面内两轴 = 局部 +Y × 40mm、局部 +Z × 长度
    这样 GN 拿到的面既有**正确朝向**，也有**正确长度**。
    """
    verts, faces = [], []
    for p in plist:
        sx, sy, sz = p["size"]                 # (40, 40, 长度)
        cx, cy, cz = p["pos"]
        basis = p["meta"].get("basis")
        if basis:
            ax, ay, az = basis                 # 世界坐标下的局部 X/Y/Z
        else:
            ax, ay, az = (1, 0, 0), (0, 1, 0), (0, 0, 1)
        hy, hz = sy / 2.0, sz / 2.0            # 面内半宽（40/2）、半长
        b = len(verts)
        # 顶点顺序保证法向 = +X（x = y × z）
        for fy, fz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            verts.append((cx + fy * hy * ay[0] + fz * hz * az[0],
                          cy + fy * hy * ay[1] + fz * hz * az[1],
                          cz + fy * hy * ay[2] + fz * hz * az[2]))
        faces.append((b, b + 1, b + 2, b + 3))
    me = bpy.data.meshes.new(name)
    created.append(me)
    me.from_pydata(verts, [], faces)
    me.validate()
    me.update()
    ob = _new_object(name, me, coll, created)
    if mat:
        ob.data.materials.append(mat)
    return ob


def _profile_face(part, coll, mat, created):
    """每根型材以面片包围盒中心为原点，局部 +Y 对齐特征面的法向。"""
    _, width, height = part["size"]
    if part["meta"]["role"] == "rail":
        width, height = height, width  # 横梁节点沿局部 X 生成，立柱沿局部 Z。
    face = {"size": (0.0, width, height), "pos": (0.0, 0.0, 0.0),
            "meta": {"basis": ((0, 1, 0), (-1, 0, 0), (0, 0, 1))}}
    ob = _faces_from_profiles(part["id"], [face], coll, mat, created)
    normal_x, normal_y, _ = part["meta"]["basis"][0]
    ob.location = part["pos"]
    ob.rotation_euler.z = atan2(-normal_x, normal_y)
    return ob


def _build_profile_caps(posts, structure, tag, coll, created, warnings):
    """按立柱的截面和顶面位置生成朝 +Z 的端盖面片。"""
    cap_basis = ((0, 0, 1), (1, 0, 0), (0, 1, 0))
    caps = []
    for post in posts:
        x, y, z = post["pos"]
        width, depth, height = post["size"]
        caps.append({"pos": (x, y, z + height / 2), "size": (0, width, depth),
                     "meta": {"basis": cap_basis}})

    ob = _faces_from_profiles(f"SM_Cab{tag}_Profiles_Cab", caps, coll, None, created)
    _reparent(ob, structure)
    if _attach_gn(ob, preferred=PROFILE_CAP_GN_NAME) is None:
        warnings.append(f"找不到端盖节点组 {PROFILE_CAP_GN_NAME}，保留立柱顶面片。")
    return ob


def _aabb_parts(parts, exclude_roles=(), *, exclude_xy_roles=()):
    """直接从零件清单算世界轴对齐包围盒（不依赖场景里的几何）。

    面片化的型材没有厚度，用物体量 bbox 会漏掉 40mm，所以校验以零件为准。
    """
    lo = [1e9] * 3
    hi = [-1e9] * 3
    for p in parts:
        role = p["meta"].get("role")
        if role in exclude_roles:
            continue
        h = [p["size"][0] / 2.0, p["size"][1] / 2.0, p["size"][2] / 2.0]
        basis = p["meta"].get("basis") or [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        for i in ((2,) if role in exclude_xy_roles else (0, 1, 2)):
            ext = sum(abs(h[k] * basis[k][i]) for k in range(3))
            lo[i] = min(lo[i], p["pos"][i] - ext)
            hi[i] = max(hi[i], p["pos"][i] + ext)
    return [round(hi[i] - lo[i], 6) for i in range(3)]


def build(w=None, d=None, h=None, x_off=0.0, tag="", purge=True, check_bbox=False,
          *, door_handle_index=None, door_ratio=None):
    """建一台柜子。

    door_ratio : 可选门区比例，仅对上门下抽屉的柜型生效，默认采用规则值。
    x_off      : 沿 X 的摆放偏移（并排多台时用）
    tag        : 命名后缀，如 "_A"；用于区分多台，避免重名
    purge      : 建成后是否替换当前场景中此前生成的柜体
    check_bbox : 是否严格校验柜身宽深和含底部件的总高（默认关）
    door_handle_index : 兼容旧调用，仅用于核对。各门按有窗 0、无窗 1 自动选把手。
    """
    previous = _cabinet_objects() if purge else []
    return _build(w, d, h, x_off, tag, check_bbox, previous,
                  door_handle_index=door_handle_index, door_ratio=door_ratio)


def _build(w, d, h, x_off, tag, check_bbox, previous, *, select_result=True,
           door_handle_index=None, door_ratio=None):
    if bpy.context.mode != "OBJECT":
        raise RuntimeError("生成柜体需要物体模式。请在 3D 视口按 Tab 退出编辑模式，再运行建柜命令。")
    if door_handle_index is not None and (type(door_handle_index) is not int or door_handle_index not in (0, 1)):
        raise ValueError("door_handle_index 需为 0、1 或 None")
    w = w if w is not None else CAB_W
    d = d if d is not None else CAB_D
    h = h if h is not None else CAB_H

    res = layout.build_layout(w, d, h, name_tag=tag, door_ratio=door_ratio)
    if not res["ok"]:
        raise RuntimeError("这个规格不能生成：" + "；".join(res["errors"]))
    if door_handle_index is not None and any(
        part["meta"]["handle_variant"] != door_handle_index
        for part in res["parts"] if "handle_variant" in part["meta"]
    ):
        raise ValueError("拉手版本与门板不匹配，请省略 door_handle_index，按各扇门的开窗情况自动选择。")

    original_names = [(ob, ob.name) for ob in previous]
    created = []
    try:
        # 让出正式名称，旧柜保留到新柜构建成功。
        for i, (ob, _) in enumerate(original_names):
            _remember_gn(ob)
            ob.name = f"__CabinetRebuild_{i}"
        # 集合名称用厘米标记柜身尺寸。
        size_cm = "_".join(str(round(res[axis] * 100)) for axis in ("w", "d", "h"))
        collection_name = f"Cab_{size_cm}"
        coll = bpy.data.collections.new(collection_name)
        created.append(coll)
        coll["cabinet_generated"] = True
        bpy.context.scene.collection.children.link(coll)
        stats = _assemble(res, w, d, h, x_off, tag, check_bbox, coll, created,
                          select_result=select_result)
    except BaseException:
        if created:
            bpy.data.batch_remove(ids=created)
        for ob, name in original_names:
            ob.name = name
        raise
    if previous:
        _keep_geometry_groups(previous)
        _remove_cabinets(previous)
    if bpy.data.collections.get(collection_name) is None:
        coll.name = collection_name
    stats["collection"] = coll.name
    return stats


def _assemble(res, w, d, h, x_off, tag, check_bbox, coll, created, *, select_result=True):
    root = _empty(f"{ROOT_PREFIX}{tag}", (0, 0, 0), coll, created)
    root["cabinet_tag"] = tag
    if res.get("door_ratio") is not None:
        root["cabinet_door_ratio"] = float(res["door_ratio"])
    root["cabinet_dimensions_m"] = [res[axis] for axis in ("w", "d", "h")]
    structure = _empty(f"SM_Cab{tag}_structure", STRUCTURE_ORIGIN, coll, created)
    structure["physics_role"] = "articulation_base"
    _reparent(structure, root)

    made = [structure]
    warnings = list(res.get("warnings", ()))

    # 关节锚点：门和抽屉的 pivot 空物体先建好
    pivots = {}
    for j in res["joints"]:
        p = _empty(j["child"].replace("SM_Cab", "ART_Cab"), j["anchor"], coll, created)
        axis = j["axis"]
        axis_index = [abs(component) for component in axis].index(1.0)
        lower, upper = j["limit"]
        if j["type"] == "revolute":
            upper = DOOR_JOINT_OPEN_DEG
        if axis[axis_index] < 0:
            lower, upper = -upper, 0.0 - lower

        # 关闭时关节对齐 ART 的原点和朝向。两端位置分别使用对应刚体的局部坐标。
        p["joint_type"] = j["type"]
        p["joint_axis"] = "XYZ"[axis_index]
        p["joint_local_pos0"] = [coord - offset for coord, offset in zip(j["anchor"], STRUCTURE_ORIGIN)]
        p["joint_local_rot0"] = [1.0, 0.0, 0.0, 0.0]
        p["joint_local_pos1"] = [0.0, 0.0, 0.0]
        p["joint_local_rot1"] = [1.0, 0.0, 0.0, 0.0]
        p["joint_lower_limit"] = lower
        p["joint_upper_limit"] = upper
        p["joint_unit"] = j["unit"]
        _reparent(p, root)
        pivots[j["child"]] = p
        made.append(p)

    # 零件
    slide_sets = {"L": [], "R": []}
    profile_sets = {"post": [], "rail": []}
    door_panels = {}
    door_windows = {}
    panel_sources = {}
    drawer_collider_sources = []
    for part in res["parts"]:
        if not part["meta"].get("build", True):
            continue
        role = part["meta"].get("role", "")
        if role == "slide":
            slide_sets[part["meta"]["side"]].append(part)
            continue
        if role == "slide_block":
            pivot = pivots[part["meta"]["joint_child"]]
            ob = _build_slide_block(part, pivot, tag, coll, created)
            made.append(ob)
            drawer_collider_sources.append((ob, part))
            continue
        # 型材先按类别收集，再逐根生成带朝向和长度的面片。
        if role in ("post", "rail"):
            profile_sets[role].append(part)
            continue
        structure_panel = role in {"divider", "back", "bottom", "side", "top"} or (
            role == "shelf" and part["id"].endswith("_Shelf_Bottom")
        )
        material_name = "M_steel_structure" if structure_panel else part["meta"].get("material", "M_Steel")
        position = part["pos"]
        if role == "caster":
            x, y, z = position
            position = (x - copysign(CASTER_X_INSET, x), y, z)
        cabinet_panel = structure_panel or role == "shelf"
        if cabinet_panel:
            ob = _build_cabinet_panel(part, material_name, coll, created, warnings, panel_sources)
        elif role == "door_window":
            ob = _build_window_face(part, material_name, coll, created)
        else:
            ob = _box(part["id"], part["size"], position, material_name, coll, created,
                      origin_y=part["meta"].get("origin_y"), origin_z=part["meta"].get("origin_z"))

        # 型材朝向：把 layout 给的基向量变成物体的旋转
        # （GN 实例化真实截面时，"长度方向 + 特征面朝哪"全靠这个旋转）
        basis = part["meta"].get("basis")
        if basis:
            rot = Matrix((tuple(basis[0]), tuple(basis[1]), tuple(basis[2]))).transposed()
            ob.rotation_euler = rot.to_euler()
            ob["feature"] = part["meta"].get("feature", "")
            ob["feature_dir"] = part["meta"].get("feature_dir", "")

        # 拉手：挂上对应节点组，并把该档的 L（毫米）写进端口
        #   抽屉 → 手柄L，门 → 门把手L
        if role == "handle":
            which = "Drawer" if "Drawer" in part["id"] else ("Door" if "Door" in part["id"] else None)
            sock_name = HANDLE_GN_SOCKET.get(which)
            if sock_name:
                ng_h = _find_handle_gn(which, sock_name)
                if ng_h:
                    md_h = ob.modifiers.new(ng_h.name, "NODES")
                    md_h.node_group = ng_h
                    inputs = {it.name: it for it in ng_h.interface.items_tree
                              if it.item_type == "SOCKET" and it.in_out == "INPUT"}
                    if sock_name in inputs:
                        l_mm = round(float(part["meta"].get("L", part["size"][0])) * 1000.0, 1)
                        _set_mod_input(md_h, inputs[sock_name].identifier, l_mm)
                        ob["handle_L_mm"] = l_mm
                    material_input = inputs.get("Material")
                    if (which == "Door" and material_input is not None
                            and material_input.socket_type == "NodeSocketMaterial"
                            and material_input.default_value is not None):
                        result = _set_mod_input(md_h, material_input.identifier,
                                                material_input.default_value)
                        if result not in ("idprop", "interface"):
                            raise RuntimeError(f"{ob.name} 的 {material_input.name} 写入失败：{result}")
                    variant = inputs.get(DOOR_HANDLE_VARIANT_SOCKET)
                    if which == "Door" and variant is not None and variant.socket_type == "NodeSocketInt":
                        handle_index = part["meta"]["handle_variant"]
                        result = _set_mod_input(md_h, variant.identifier, handle_index)
                        if result not in ("idprop", "interface"):
                            raise RuntimeError(f"{ob.name} 的 {variant.name} 写入失败：{result}")

        # 锁等零件可显式指定关节；门和抽屉组仍按原来的零件命名匹配。
        joint_child = part["meta"].get("joint_child")
        if role == "hinge_base":
            parent = structure
        elif joint_child is not None:
            parent = pivots[joint_child]
        else:
            parent = next((piv for child_id, piv in pivots.items()
                           if part["id"] == child_id or part["id"].startswith(child_id + "_")), structure)
        _reparent(ob, parent)
        if role == "drawer_box":
            drawer_collider_sources.append((ob, part))
        if role in ("foot", "caster", "drawer_face", "door"):
            ob[COLLISION_APPROXIMATION] = "convexHull"
        elif role in ("handle", "lock"):
            ob[COLLISION_APPROXIMATION] = "convexDecomposition"
        elif role in ("drawer_center_profile", "shelf") or material_name == "M_steel_structure":
            ob[COLLISION_APPROXIMATION] = "boundingCube"

        if role == "foot":
            _set_foot_inputs(ob, part["meta"])
        elif role == "caster":
            part_no = part["meta"]["part_no"]
            if _attach_caster_gn(ob, part_no) is None:
                warning = f"找不到使用 {part_no} 集合的脚轮节点组，保留占位块。"
                if warning not in warnings:
                    warnings.append(warning)
        elif role == "drawer_center_profile":
            part_no = part["meta"]["part_no"]
            ob["part_no"] = part_no
            ob["length_mm"] = round(part["size"][2] * 1000, 3)
            group = _named_geometry_group(PANEL_GN_NAME)
            socket = _panel_object_socket(group)
            source = bpy.data.objects.get(part_no)
            if socket is None or source is None or source.type != "MESH":
                warnings.append(f"{ob.name} 缺少 {PANEL_GN_NAME} 的 Object 输入或 {part_no} 样件，保留占位块。")
            else:
                _set_panel_objects(ob, group, ((socket, source),))
                _attach_weighted_normals(ob)
        elif role == "drawer_box":
            if _attach_panel_gn(ob, role) is None:
                _set_drawer_box_height(ob, part["meta"]["side_h_mm"])
        elif role == "door":
            door_panels[part["id"]] = ob
        elif role == "door_window":
            if joint_child.rsplit("_", 1)[-1].startswith("R"):
                # 父级设好后仅镜像局部 X，窗片的法向和原点保持原位。
                ob.scale.x = -1.0
            door_windows[joint_child] = ob
        elif role in PANEL_GN_SOURCES and not cabinet_panel:
            _attach_panel_gn(ob, role)
        elif role == "lock":
            _attach_lock_gn(ob, part["meta"]["part_no"])
        elif role in ("hinge", "hinge_base"):
            _set_hinge_direction(ob, part["meta"], created)
        if role == "handle" and (direction := part["meta"].get("side")) is not None:
            _set_handle_direction(ob, direction)
        made.append(ob)

    # 窗片物体生成后，再为对应门板设置两个物体输入。
    for door_id, ob in door_panels.items():
        _attach_panel_gn(ob, "door", window=door_windows.get(door_id))
        _attach_door_smoothing(ob)
        _attach_weighted_normals(ob)

    # 滑轨片体：左侧 1、右侧 2，面数随抽屉数量变化。
    for side, parts in slide_sets.items():
        if parts:
            made.append(_build_slide_group(side, parts, structure, tag, coll, created))

    # 每根型材作为独立 Mesh 直接挂在柜身下。旧分组名只用于查找节点组。
    for role, suffix in (("post", "Post"), ("rail", "Rail")):
        profiles = profile_sets[role]
        if not profiles:
            continue
        legacy_name = f"SM_Cab{tag}_Profiles_{suffix}"
        section = profiles[0]["meta"]["section"]
        post_group = _post_profile_group(legacy_name, section, created) if role == "post" else None
        if role == "post" and post_group is None:
            warnings.append(f"{section} 缺少匹配的截面或节点组，立柱保留带方向的面片。")
        mat = _mat("M_Alu")
        for part in profiles:
            ob = _profile_face(part, coll, mat, created)
            ob["face_count"] = 1
            ob["gn_role"] = f"profile_{role}"
            ob[COLLISION_APPROXIMATION] = "boundingCube"
            _reparent(ob, structure)
            if post_group is not None:
                ob.modifiers.new(post_group.name, "NODES").node_group = post_group
            elif role == "rail":
                _attach_gn(ob, (_GN_MEMORY.get(legacy_name),), preferred=PROFILE_GN_NAMES[role])
            if ob.modifiers:
                _set_gn_material(ob.modifiers[-1], "M_Steel_brushed")
                _attach_weighted_normals(ob)
            made.append(ob)

    if profile_sets["post"]:
        made.append(_build_profile_caps(profile_sets["post"], structure, tag, coll, created, warnings))

    # 先挂好所有修改器，再清理占位网格上的材质槽。
    for ob in made:
        if ob.type == "MESH" and ob.modifiers:
            ob.data.materials.clear()

    # 并排偏移：动根节点即可，子物体跟着走
    if x_off:
        bpy.context.view_layer.update()
        root.location.x += x_off
        bpy.context.view_layer.update()

    # 包围盒：只作参考数值，默认不做判定
    # （面片化的型材没有厚度，量物体会漏；这里算的是零件清单，属于 layout 自检）
    bpy.context.view_layer.update()
    # 柜身宽深沿用框架外形；脚杯、脚轮与合页的外凸计入实际包围盒。
    bbox_body = _aabb_parts(res["parts"], exclude_roles=("handle",),
                            exclude_xy_roles=("foot", "caster", "hinge", "hinge_base"))
    bbox_all = _aabb_parts(res["parts"])
    design_size = [res["w"], res["d"], res["h"]]
    bbox_ok = all(abs(actual - target) < 2e-3 for actual, target in zip(bbox_body, design_size))
    if check_bbox and not bbox_ok:
        raise RuntimeError(f"包围盒不符：实际 {bbox_body}，设计 {design_size}")

    if select_result:
        for ob in bpy.context.selected_objects:
            ob.select_set(False)
        for ob in made:
            ob.select_set(True)

    for source, part in drawer_collider_sources:
        collider = _build_drawer_collider(source, part, coll, created, warnings)
        if collider is not None:
            made.append(collider)

    _keep_geometry_groups(made)
    stats = {
        "spec": [w, d, h],
        "tag": tag,
        "x_off": x_off,
        "cabinet_type": res["units"][0]["stats"].get("label") if res["units"] else None,
        "objects": len(made),
        "mesh_parts": len([o for o in made if o.type == "MESH"]),
        "joints": len(res["joints"]),
        "bbox_body_xyz": bbox_body,
        "bbox_with_handles_xyz": bbox_all,
        "bbox_ok": bbox_ok,          # 仅记录，不是判据（需要门时传 check_bbox=True）
        "warnings": warnings,
        "decisions": res["decisions"],
    }
    return stats


def purge_tag(tag):
    """只删除指定 tag 的柜体装配，并记住它挂的节点组。"""
    objects = _cabinet_objects(tag)
    for ob in objects:
        _remember_gn(ob)
    if objects:
        _remove_cabinets(objects)
    return len(objects)


def rebuild(spec, x_off=0.0, *, select_result=True, door_handle_index=None):
    """新柜构建成功后替换同 tag 的旧柜，规格形如 (w, d, h, '_B')。"""
    w, d, h, tag = spec
    previous = _cabinet_objects(tag)
    stats = _build(w, d, h, x_off, tag, False, previous, select_result=select_result,
                   door_handle_index=door_handle_index)
    stats["removed_old"] = len(previous)
    return stats


def build_batch(*, start_x=0.0, step=2.0, interval=0.04, tag_prefix="_Batch01", start_index=1):
    """在当前 Blender 窗口逐台重建档位，同一批次的编号与位置可用于续跑。"""
    if not all(isfinite(v) for v in (start_x, step)) or step <= 0:
        raise ValueError("X 坐标需为有限值，间距需大于 0")
    specs = layout.rules.variants()

    def make(i):
        spec = specs[i]
        tag = f"{tag_prefix}_{i+1:02d}"
        rebuild((spec["unit_width"], spec["depth"], spec["height"], tag),
                x_off=start_x + i * step, select_result=False)

    _run_batch(len(specs), make, interval, start_index)


def _grid_items(grid):
    """启动计时器前固定本批尺寸和坐标，避免控制台编辑影响运行中的任务。"""
    items = []
    for (w, d, h), x, y in grid:
        if not all(isfinite(v) for v in (w, d, h, x, y)):
            raise ValueError("柜体尺寸和坐标必须是有限数值")
        items.append(((w, d, h), x, y))
    if not items:
        raise ValueError("请提供至少一组 ((宽, 深, 高), X, Y)，单位为米")
    return items


def _grid_roots(x, y):
    return [ob for ob in bpy.context.scene.objects
            if "cabinet_dimensions_m" in ob
            and abs(ob.matrix_world.translation.x - x) < 0.01
            and abs(ob.matrix_world.translation.y - y) < 0.01]


def build_grid(grid, interval=1.0, start_index=1):
    """按传入的 ((宽, 深, 高), X, Y) 序列逐台新建，单位为米，序号从 1 开始。"""
    grid = _grid_items(grid)

    def make(i):
        (w, d, h), x, y = grid[i]
        if _grid_roots(x, y):
            raise RuntimeError(f"第 {i+1} 个位置已有柜子。回放请用 replay_grid(grid)，续建请指定 start_index。")
        result = _build(w, d, h, 0.0, "", False, [], select_result=False)
        coll = bpy.data.collections[result["collection"]]
        root = next(ob for ob in coll.objects if "cabinet_dimensions_m" in ob)
        root.location = (x, y, 0.0)

    _run_batch(len(grid), make, interval, start_index)


def replay_grid(grid, interval=1.0):
    """按传入的尺寸和位置依次显示已有柜子，不重建模型。停止时恢复显示。"""
    grid = _grid_items(grid)
    layer = bpy.context.view_layer
    names = []
    for i, (spec, x, y) in enumerate(grid, 1):
        roots = _grid_roots(x, y)
        if len(roots) != 1 or any(abs(v - expected) > 1e-5
                                  for v, expected in zip(roots[0]["cabinet_dimensions_m"], spec)):
            raise RuntimeError(f"第 {i} 个位置没有唯一匹配的展示柜")
        matches = [c for c in roots[0].users_collection if c.get("cabinet_generated")]
        if len(matches) != 1 or matches[0].name not in layer.layer_collection.children:
            raise RuntimeError(f"第 {i} 台柜子缺少独立的顶层集合")
        name = matches[0].name
        if name in names or not layer.layer_collection.children[name].is_visible:
            raise RuntimeError(f"请检查集合 {name} 是否独立且可见")
        names.append(name)

    def restore():
        for name in names:
            item = layer.layer_collection.children.get(name)
            if item and item.hide_viewport:
                item.hide_viewport = False

    def reveal(i):
        layer.layer_collection.children[names[i]].hide_viewport = False

    _run_batch(len(names), reveal, interval, cleanup=restore, delay=interval)
    try:
        for name in names:
            layer.layer_collection.children[name].hide_viewport = True
    except Exception:
        stop_batch()
        raise


def _run_batch(total, action, interval, start_index=1, *, cleanup=None, delay=0.0):
    """每次计时器回调只处理一台，留出独立的视口刷新时间。"""
    window = bpy.context.window
    if window is None:
        raise RuntimeError("批量任务需要在 Blender 界面内启动")
    if not isfinite(interval) or interval <= 0:
        raise ValueError("间隔秒数必须大于 0")
    if not isinstance(start_index, int) or not 1 <= start_index <= total:
        raise ValueError(f"start_index 必须在 1 到 {total} 之间")

    namespace = bpy.app.driver_namespace
    current = namespace.get(BATCH_TIMER_KEY)
    if current is not None and bpy.app.timers.is_registered(current):
        raise RuntimeError("已有柜体批量任务在运行")
    scene = window.scene
    layer = window.view_layer
    manager = bpy.context.window_manager
    index = start_index - 1
    due = monotonic() + delay

    def finish():
        namespace.pop(BATCH_TIMER_KEY, None)
        if cleanup:
            cleanup()

    def build_next():
        nonlocal index, due
        if window not in list(manager.windows) or window.scene != scene or window.view_layer != layer:
            finish()
            return None
        remaining = due - monotonic()
        if remaining > 0:
            return remaining
        try:
            with bpy.context.temp_override(window=window):
                if bpy.context.mode != "OBJECT":
                    return float(interval)
                action(index)
                for area in window.screen.areas:
                    if area.type in {"VIEW_3D", "OUTLINER"}:
                        area.tag_redraw()
        except Exception as exc:
            finish()
            raise RuntimeError(f"柜体批量任务停在第 {index+1} 台：{exc}") from exc
        index += 1
        print(f"[{index:02d}/{total:02d}] 完成")

        if index == total:
            finish()
            return None
        due = monotonic() + interval
        return float(interval)

    build_next.finish = finish
    bpy.app.timers.register(build_next, first_interval=float(delay))
    namespace[BATCH_TIMER_KEY] = build_next
    print(f"柜体批量任务已启动：第 {start_index} 台到第 {total} 台")


def stop_batch():
    """停止后续柜体生成，已完成的柜体保留。"""
    callback = bpy.app.driver_namespace.pop(BATCH_TIMER_KEY, None)
    if callback is not None and bpy.app.timers.is_registered(callback):
        bpy.app.timers.unregister(callback)
        if hasattr(callback, "finish"):
            callback.finish()
        print("柜体批量任务已停止")
        return True
    return False


# 三种柜型各一台（并排摆放）
SET_SPECS = [
    (0.90, 0.60, 1.60, "_A"),   # 全抽屉工具柜
    (0.90, 0.60, 1.80, "_B"),   # 门上抽屉下（2 层板）
    (0.90, 0.60, 2.00, "_C"),   # 全门高柜（3 层板 + 门分 2 节）
]


def build_set(gap=0.30):
    """把三种柜型并排建在同一场景里。"""
    out = []
    x = 0.0
    for i, (w, d, h, tag) in enumerate(SET_SPECS):
        s = build(w, d, h, x_off=x, tag=tag, purge=(i == 0))
        out.append(s)
        x += w + gap
    return out


if __name__ == "__main__":
    for s in build_set():
        print("BUILD " + str(s))
