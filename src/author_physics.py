"""将 Blender 导出的柜子和地面标记转换为 USD 物理属性。"""

import argparse
from collections import Counter, defaultdict
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdPhysics, UsdShade

# Blender 通过 runpy.run_path 调用 mark_ground 时不会自动加载同目录模块。
HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from cabinet_properties import (
    CONTACT_REGION_ATTRIBUTE,
    CONTACT_REGION_MATERIALS,
    NONVISUAL_MATERIALS,
    PHYSICS_MATERIALS,
    is_drawer_block_collider,
)


APPROXIMATIONS = {
    token.lower(): token for token in (
        "boundingCube", "boundingSphere", "convexHull", "convexDecomposition",
    )
}
JOINT_TYPES = {
    "revolute": UsdPhysics.RevoluteJoint,
    "prismatic": UsdPhysics.PrismaticJoint,
}
COLLIDER_NAME = re.compile(r"_collider(?:[._]\d+)?$", re.IGNORECASE)
DRAWER_PAIR_PART = re.compile(
    r"_Drawer_(?P<column>[LR]?)(?P<row>[1-9]\d*)_(?P<part>Face|Bottom_collider)(?:[._]\d+)?$",
    re.IGNORECASE,
)


def property_value(prim, namespace, name, *, required=False):
    attr = prim.GetAttribute(f"{namespace}:{name}")
    value = attr.Get() if attr else None
    if value is None and required:
        raise ValueError(f"{prim.GetPath()} 缺少 {namespace}:{name}")
    return value


def vector(prim, namespace, name, size):
    value = property_value(prim, namespace, name, required=True)
    if len(value) != size or not all(math.isfinite(number) for number in value):
        raise ValueError(f"{prim.GetPath()} 的 {name} 必须是 {size} 个有限数值")
    return value


def rotation(prim, namespace, name):
    w, x, y, z = vector(prim, namespace, name, 4)
    quat = Gf.Quatf(w, x, y, z)
    if not math.isclose(quat.GetLength(), 1.0, abs_tol=1e-4):
        raise ValueError(f"{prim.GetPath()} 的 {name} 必须是归一化四元数（WXYZ）")
    return quat.GetNormalized()


def nearest_ancestor_path(prim, paths):
    while prim and not prim.IsPseudoRoot():
        if prim.GetPath() in paths:
            return prim.GetPath()
        prim = prim.GetParent()
    return None


def author_joint_resistance(joint_prim, link, namespace, axis, effort_scale):
    static = property_value(link, namespace, "joint_static_friction_effort_si")
    dynamic = property_value(link, namespace, "joint_dynamic_friction_effort_si")
    if static is None and dynamic is None:
        return
    if (static is None or dynamic is None
            or not all(math.isfinite(value) for value in (static, dynamic))
            or not 0 <= dynamic <= static):
        raise ValueError(f"{link.GetPath()} 的关节阻力须同时填写，且静阻力 ≥ 动阻力 ≥ 0")

    # 用通用 USD 接口写入 PhysX schema，后处理脚本可在常规 pxr 环境运行。
    joint_prim.AddAppliedSchema(f"PhysxJointAxisAPI:{axis}")
    for name, value in (("staticFrictionEffort", static), ("dynamicFrictionEffort", dynamic)):
        joint_prim.CreateAttribute(f"physxJointAxis:{axis}:{name}",
                                   Sdf.ValueTypeNames.Float, custom=False).Set(value / effort_scale)


def author_joint(stage, path, base, link, namespace, meters_per_unit, kilograms_per_unit, transforms):
    kind = property_value(link, namespace, "joint_type", required=True)
    axis = property_value(link, namespace, "joint_axis", required=True)
    unit = property_value(link, namespace, "joint_unit", required=True)
    if kind not in JOINT_TYPES or axis not in ("X", "Y", "Z"):
        raise ValueError(f"{link.GetPath()} 的关节类型或轴无效（{kind}, {axis}）")
    if unit != ("m" if kind == "prismatic" else "deg"):
        raise ValueError(f"{link.GetPath()} 的 {kind} 关节单位无效（{unit}）")

    lower = float(property_value(link, namespace, "joint_lower_limit", required=True))
    upper = float(property_value(link, namespace, "joint_upper_limit", required=True))
    if not (math.isfinite(lower) and math.isfinite(upper) and lower <= 0 <= upper
            and lower < upper):
        raise ValueError(f"{link.GetPath()} 的关节限位必须有行程且包含关闭零位")

    pos0 = Gf.Vec3d(*vector(link, namespace, "joint_local_pos0", 3)) / meters_per_unit
    pos1 = Gf.Vec3d(*vector(link, namespace, "joint_local_pos1", 3)) / meters_per_unit
    rot0 = rotation(link, namespace, "joint_local_rot0")
    rot1 = rotation(link, namespace, "joint_local_rot1")
    body0_world = transforms.GetLocalToWorldTransform(base)
    body1_world = transforms.GetLocalToWorldTransform(link)
    delta_m = (body0_world.Transform(pos0) - body1_world.Transform(pos1)).GetLength() * meters_per_unit
    if delta_m > 0.0005:
        raise ValueError(f"{link.GetPath()} 关闭时两侧锚点相差 {delta_m * 1000:.3f} mm")

    world_rot0 = body0_world.ExtractRotationQuat().GetNormalized() * Gf.Quatd(rot0)
    world_rot1 = body1_world.ExtractRotationQuat().GetNormalized() * Gf.Quatd(rot1)
    if abs(Gf.Dot(world_rot0, world_rot1)) < math.cos(math.radians(0.1) / 2):
        raise ValueError(f"{link.GetPath()} 关闭时两侧关节朝向不一致")

    joint = JOINT_TYPES[kind].Define(stage, path)
    joint.CreateBody0Rel().SetTargets([base.GetPath()])
    joint.CreateBody1Rel().SetTargets([link.GetPath()])
    joint.CreateAxisAttr(axis)
    joint.CreateLocalPos0Attr(Gf.Vec3f(pos0))
    joint.CreateLocalPos1Attr(Gf.Vec3f(pos1))
    joint.CreateLocalRot0Attr(rot0)
    joint.CreateLocalRot1Attr(rot1)
    limit_scale = meters_per_unit if kind == "prismatic" else 1.0
    joint.CreateLowerLimitAttr(lower / limit_scale)
    joint.CreateUpperLimitAttr(upper / limit_scale)
    joint.CreateCollisionEnabledAttr(True)
    effort_axis = "linear" if kind == "prismatic" else "angular"
    effort_scale = kilograms_per_unit * meters_per_unit
    if kind == "revolute":
        effort_scale *= meters_per_unit
    author_joint_resistance(joint.GetPrim(), link, namespace, effort_axis, effort_scale)
    return kind


def collect_colliders(prims, body_paths, namespace):
    markers = {}
    for prim in prims:
        approximation = property_value(prim, namespace, "collision_approximation")
        if approximation is None:
            continue
        mode = APPROXIMATIONS.get(str(approximation).strip().lower())
        if mode is None:
            raise ValueError(f"{prim.GetPath()} 的碰撞近似方式不支持（{approximation}）")
        name = property_value(prim, namespace, "blender:object_name") or prim.GetName()
        markers[prim.GetPath()] = (mode, bool(COLLIDER_NAME.search(name)), name)

    colliders = []
    unmatched_markers = set(markers)
    bodies_without_colliders = body_paths.copy()
    for mesh in prims:
        if not mesh.IsA(UsdGeom.Mesh):
            continue
        marker_path = nearest_ancestor_path(mesh, markers)
        if marker_path is None:
            continue
        body_path = nearest_ancestor_path(mesh, body_paths)
        if body_path is None:
            raise ValueError(f"{mesh.GetPath()} 没有归属的柜体刚体")
        mode, hidden, name = markers[marker_path]
        colliders.append((mesh, mode, hidden, name))
        unmatched_markers.discard(marker_path)
        bodies_without_colliders.discard(body_path)

    if unmatched_markers:
        paths = ", ".join(map(str, sorted(unmatched_markers)))
        raise ValueError(f"这些碰撞标记找不到可编辑的 Mesh，检查 USD 实例设置：{paths}")
    if bodies_without_colliders:
        paths = ", ".join(map(str, sorted(bodies_without_colliders)))
        raise ValueError(f"这些刚体没有碰撞网格：{paths}")
    return colliders


def author_drawer_filtered_pairs(colliders):
    """每个有下邻层的抽屉面板，过滤它与同列下邻抽屉盒碰撞体的接触。"""
    faces = {}
    bottom_paths = {}
    for mesh, _, _, name in colliders:
        match = DRAWER_PAIR_PART.search(name)
        if match is None:
            continue
        key = (match["column"].upper(), int(match["row"]))
        if match["part"].lower() == "face":
            faces.setdefault(key, []).append(mesh)
        else:
            bottom_paths.setdefault(key, []).append(mesh.GetPath())

    pair_count = 0
    for (column, row), meshes in faces.items():
        # layout.py 从最下层起编号。左、右列各自计算相邻层。
        targets = bottom_paths.get((column, row - 1))
        if not targets:
            continue
        for face in meshes:
            pairs = UsdPhysics.FilteredPairsAPI.Apply(face).CreateFilteredPairsRel()
            existing = set(pairs.GetTargets())
            for target in targets:
                if target not in existing and not pairs.AddTarget(target):
                    raise ValueError(f"{face.GetPath()} 无法写入碰撞过滤目标 {target}")
                pair_count += 1
    return pair_count


def inherited_tag(prim, cabinet, namespace, name):
    while prim and prim != cabinet:
        value = property_value(prim, namespace, name)
        if value is not None:
            return value
        prim = prim.GetParent()
    return None


def split_contact_colliders(stage, source):
    mesh = UsdGeom.Mesh(source)
    primvar = UsdGeom.PrimvarsAPI(source).GetPrimvar(CONTACT_REGION_ATTRIBUTE)
    regions = primvar.ComputeFlattened() if primvar else None
    counts = mesh.GetFaceVertexCountsAttr().Get()
    indices = mesh.GetFaceVertexIndicesAttr().Get()
    points = mesh.GetPointsAttr().Get()
    if (regions is None or primvar.GetInterpolation() != UsdGeom.Tokens.uniform
            or not counts or not points or not indices or len(regions) != len(counts)
            or set(regions) != set(CONTACT_REGION_MATERIALS) or sum(counts) != len(indices)):
        raise ValueError(f"{source.GetPath()} 的接触区域与网格面不匹配，请从已执行 apply() 的 Blender 网格重新导出")

    faces_by_region = defaultdict(list)
    offset = 0
    for count, region in zip(counts, regions):
        faces_by_region[region].append(indices[offset:offset + count])
        offset += count

    # 每个凸碰撞形状只绑定一种材质。子网格沿用可见网格的局部坐标和刚体。
    colliders = []
    for region, faces in sorted(faces_by_region.items()):
        key = CONTACT_REGION_MATERIALS[region]
        vertex_map = {}
        face_indices = [vertex_map.setdefault(index, len(vertex_map)) for face in faces for index in face]
        local_points = [points[index] for index in vertex_map]
        path = source.GetPath().AppendChild(f"Collider_{key}")
        collider = UsdGeom.Mesh.Define(stage, path)
        collider.CreatePointsAttr(local_points)
        collider.CreateFaceVertexCountsAttr([len(face) for face in faces])
        collider.CreateFaceVertexIndicesAttr(face_indices)
        collider.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        collider.CreateOrientationAttr(mesh.GetOrientationAttr().Get())
        collider.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(local_points))
        collider.MakeInvisible()
        colliders.append((collider.GetPrim(), key))
    return colliders


def bind_physics_material(stage, mesh, scope, key):
    if key is None:
        return
    if key not in PHYSICS_MATERIALS:
        raise ValueError(f"{mesh.GetPath()} 的物理材质预设不存在：{key}")
    path = scope.AppendChild(key)
    material = UsdShade.Material.Get(stage, path)
    if not material:
        material = UsdShade.Material.Define(stage, path)
        static, dynamic, restitution = PHYSICS_MATERIALS[key]
        api = UsdPhysics.MaterialAPI.Apply(material.GetPrim())
        api.CreateStaticFrictionAttr(static)
        api.CreateDynamicFrictionAttr(dynamic)
        api.CreateRestitutionAttr(restitution)
    UsdShade.MaterialBindingAPI.Apply(mesh).Bind(material, materialPurpose="physics")


def bind_sensor_materials(stage, cabinet, prims, namespace):
    scope = cabinet.GetPath().AppendChild("CabinetSensorMaterials")
    materials = {}
    for mesh in prims:
        if not mesh.IsA(UsdGeom.Mesh):
            continue
        key = inherited_tag(mesh, cabinet, namespace, "nonvisual_material_id")
        if key is None:
            continue
        if key not in NONVISUAL_MATERIALS:
            raise ValueError(f"{mesh.GetPath()} 的非视觉材质预设不存在：{key}")
        base, coating, attributes = NONVISUAL_MATERIALS[key]
        binding = UsdShade.MaterialBindingAPI(mesh)
        subsets = binding.GetMaterialBindSubsets()
        targets = [subset.GetPrim() for subset in subsets] or [mesh]
        for target in targets:
            original, _ = UsdShade.MaterialBindingAPI(target).ComputeBoundMaterial(UsdShade.Tokens.full)
            if not original:
                continue
            combination = (original.GetPath(), key)
            material = materials.get(combination)
            if material is None:
                UsdGeom.Scope.Define(stage, scope)
                name = Tf.MakeValidIdentifier(f"{original.GetPrim().GetName()}_{key}_{len(materials) + 1}")
                material = UsdShade.Material.Define(stage, scope.AppendChild(name))
                prim = material.GetPrim()
                prim.GetReferences().AddInternalReference(original.GetPath())
                prim.CreateAttribute("omni:simready:nonvisual:base", Sdf.ValueTypeNames.Token).Set(base)
                prim.CreateAttribute("omni:simready:nonvisual:coating", Sdf.ValueTypeNames.Token).Set(coating)
                prim.CreateAttribute("omni:simready:nonvisual:attributes", Sdf.ValueTypeNames.TokenArray).Set(attributes)
                materials[combination] = material
            UsdShade.MaterialBindingAPI.Apply(target).Bind(material, materialPurpose=UsdShade.Tokens.full)


def author_cabinet(stage, cabinet, args, meters_per_unit, kilograms_per_unit):
    namespace = args.namespace
    cabinet_path = cabinet.GetPath()
    prims = list(Usd.PrimRange(cabinet))
    bases = [prim for prim in prims
             if property_value(prim, namespace, "physics_role") == "articulation_base"]
    if len(bases) != 1:
        raise ValueError(f"{cabinet_path} 需要恰好一个 articulation_base，实际找到 {len(bases)} 个")
    base = bases[0]
    links = [prim for prim in prims if property_value(prim, namespace, "joint_type") is not None]
    bodies = [base, *links]
    body_paths = {body.GetPath() for body in bodies}
    physics_path = cabinet_path.AppendChild("CabinetPhysics")
    if stage.GetPrimAtPath(physics_path) or any(p.HasAPI(UsdPhysics.ArticulationRootAPI) for p in prims):
        raise ValueError(f"{cabinet_path} 已有 articulation 或 CabinetPhysics，请使用原始 USD")

    for body in bodies:
        if not body.IsA(UsdGeom.Xform) or body.GetParent() != cabinet:
            raise ValueError(f"{body.GetPath()} 应为柜子根节点的直接 Xform 子级")

    colliders = collect_colliders(prims, body_paths, namespace)

    UsdGeom.Scope.Define(stage, physics_path)
    for body in bodies:
        api = UsdPhysics.RigidBodyAPI.Apply(body)
        api.CreateRigidBodyEnabledAttr(True)
        api.CreateKinematicEnabledAttr(False)
        if body == base:
            mass_kg = args.base_mass_kg
        elif property_value(body, namespace, "joint_type") == "revolute":
            mass_kg = args.door_mass_kg
        else:
            mass_kg = args.drawer_mass_kg
        if mass_kg is None:
            mass_kg = property_value(body, namespace, "mass_kg")
        if mass_kg is not None:
            mass_kg = float(mass_kg)
            if not math.isfinite(mass_kg) or mass_kg <= 0:
                raise ValueError(f"{body.GetPath()} 的质量必须为有限正数")
            UsdPhysics.MassAPI.Apply(body).CreateMassAttr(mass_kg / kilograms_per_unit)

    hidden_count = 0
    collider_count = 0
    for mesh, mode, hidden, name in colliders:
        if inherited_tag(mesh, cabinet, namespace, "physics_contact_regions"):
            shapes = split_contact_colliders(stage, mesh)
            hidden_count += len(shapes)
        else:
            key = None if is_drawer_block_collider(name) else inherited_tag(mesh, cabinet, namespace, "physics_material_id")
            shapes = [(mesh, key)]
        for shape, key in shapes:
            UsdPhysics.CollisionAPI.Apply(shape).CreateCollisionEnabledAttr(True)
            UsdPhysics.MeshCollisionAPI.Apply(shape).CreateApproximationAttr(mode)
            bind_physics_material(stage, shape, physics_path, key)
            collider_count += 1
        if hidden:
            UsdGeom.Imageable(mesh).MakeInvisible()
            hidden_count += 1

    bind_sensor_materials(stage, cabinet, prims, namespace)
    filtered_pair_count = author_drawer_filtered_pairs(colliders)

    transforms = UsdGeom.XformCache()
    joints = Counter()
    for link in links:
        joint_path = physics_path.AppendChild(f"Joint_{link.GetName()}")
        kind = author_joint(stage, joint_path, base, link, namespace,
                            meters_per_unit, kilograms_per_unit, transforms)
        joints[kind] += 1

    base_mode = args.base or property_value(cabinet, namespace, "physics_base_mode") or "fixed"
    if base_mode not in ("fixed", "floating"):
        raise ValueError(f"{cabinet_path} 的底座模式无效：{base_mode}")
    root = base
    if base_mode == "fixed":
        fixed = UsdPhysics.FixedJoint.Define(stage, physics_path.AppendChild("FixBaseToWorld"))
        fixed.CreateBody0Rel().SetTargets([base.GetPath()])
        root = fixed.GetPrim()
    UsdPhysics.ArticulationRootAPI.Apply(root)
    # 用 USD 通用接口写入 PhysX schema，常规 pxr 环境也能运行导出脚本。
    root.AddAppliedSchema("PhysxArticulationAPI")
    root.CreateAttribute("physxArticulation:enabledSelfCollisions",
                         Sdf.ValueTypeNames.Bool, custom=False).Set(True)
    return (f"{cabinet_path}: {len(bodies)} 个刚体，{collider_count} 个碰撞网格"
            f"（隐藏 {hidden_count} 个），{joints['revolute']} 个旋转关节，"
            f"{joints['prismatic']} 个滑动关节，{filtered_pair_count} 对抽屉碰撞过滤，底座 {base_mode}")


GROUND_DEFAULTS = {
    "physics_ground": True,
    "physics_static_friction": 0.5,
    "physics_dynamic_friction": 0.5,
    "physics_restitution": 0.0,
}


def author_ground(stage, namespace="userProperties"):
    """根据地面标记生成静态碰撞平面及接触材质，未标记时跳过。"""
    time = Usd.TimeCode.EarliestTime()

    def read(prim, key):
        name = f"{namespace}:{key}" if namespace else key
        attr = prim.GetAttribute(name)
        return attr.Get(time) if attr else None

    markers = [p for p in stage.Traverse() if read(p, "physics_ground")]
    if not markers:
        return []
    if len(markers) != 1:
        raise ValueError("Only one infinite ground plane may be tagged in this scene")
    marker = markers[0]
    meshes = [marker] if marker.IsA(UsdGeom.Mesh) else [
        p for p in marker.GetChildren() if p.IsA(UsdGeom.Mesh)]
    if len(meshes) != 1:
        raise ValueError(f"Expected one ground mesh at {marker.GetPath()}")
    mesh = meshes[0]
    parent = mesh.GetParent()
    cursor = mesh
    while not cursor.IsPseudoRoot():
        if cursor.HasAPI(UsdPhysics.RigidBodyAPI):
            raise ValueError(f"Ground cannot be under a rigid body: {cursor.GetPath()}")
        cursor = cursor.GetParent()
    if mesh.HasAPI(UsdPhysics.CollisionAPI):
        raise ValueError(f"Already has a collider: {mesh.GetPath()}")
    static, dynamic, bounce = [float(read(marker, k)) for k in
        ("physics_static_friction", "physics_dynamic_friction", "physics_restitution")]
    if not (math.isfinite(static) and 0 <= dynamic <= static and 0 <= bounce <= 1):
        raise ValueError(f"Invalid physics ground coefficients at {marker.GetPath()}")
    # Compute the top in mesh coordinates; keep the mesh's transform relative
    # to its parent. This also handles Blender's 'Merge Parent Xform' export.
    points = UsdGeom.Mesh(mesh).GetPointsAttr().Get(time)
    if not points:
        raise ValueError(f"No ground vertices at {mesh.GetPath()}")
    transform = UsdGeom.Xformable(mesh).GetLocalTransformation(time)
    world = UsdGeom.Xformable(mesh).ComputeLocalToWorldTransform(time)
    up = 1 if UsdGeom.GetStageUpAxis(stage) == "Y" else 2
    u = [world.GetRow(i)[up] for i in range(3)]
    axis = max(range(3), key=lambda i: abs(u[i]))
    if abs(u[axis]) < 1e-10 or any(abs(u[i]) > 1e-5 * abs(u[axis]) for i in range(3) if i != axis):
        raise ValueError("Ground must be horizontal")
    lo = [min(float(p[i]) for p in points) for i in range(3)]
    hi = [max(float(p[i]) for p in points) for i in range(3)]
    pos = [(a + b) * 0.5 for a, b in zip(lo, hi)]
    pos[axis] = hi[axis] if u[axis] > 0 else lo[axis]
    dims = [hi[i] - lo[i] for i in range(3) if i != axis]
    if min(dims) <= 0:
        raise ValueError("Invalid ground dimensions")
    prefix = str(mesh.GetName()) + "_" if marker == mesh else ""
    path = parent.GetPath().AppendChild(prefix + "GroundCollider")
    mpath = parent.GetPath().AppendChild(prefix + "GroundPhysicsMaterial")
    for proposed in (path, mpath):
        old = stage.GetPrimAtPath(proposed)
        if old and not old.GetCustomDataByKey("cabinetGroundGenerated"):
            raise ValueError(f"Ground path is in use: {proposed}")
    plane = UsdGeom.Plane.Define(stage, path)
    prim = plane.GetPrim()
    prim.SetCustomDataByKey("cabinetGroundGenerated", True)
    plane.CreateAxisAttr("XYZ"[axis])
    plane.CreateWidthAttr(dims[0])
    plane.CreateLengthAttr(dims[1])
    plane.CreateVisibilityAttr(UsdGeom.Tokens.invisible)
    matrix = Gf.Matrix4d(1).SetTranslate(Gf.Vec3d(*pos)) * transform
    if u[axis] < 0:
        invert = Gf.Matrix4d(1)
        invert[axis, axis] = -1.0
        matrix = invert * matrix
    plane.MakeMatrixXform().Set(matrix)
    UsdPhysics.CollisionAPI.Apply(prim).CreateCollisionEnabledAttr(True)
    mat = UsdShade.Material.Define(stage, mpath)
    mat.GetPrim().SetCustomDataByKey("cabinetGroundGenerated", True)
    props = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    props.CreateStaticFrictionAttr(static)
    props.CreateDynamicFrictionAttr(dynamic)
    props.CreateRestitutionAttr(bounce)
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat, materialPurpose="physics")
    return [f"{path}: static ground, static/dynamic friction={static}/{dynamic}, restitution={bounce}"]


def mark_ground(name="Ground"):
    """在 Blender 中标记地面，并注册 USD 导出回调。"""
    import bpy
    obj = bpy.context.scene.objects.get(name)
    if not obj or obj.type != "MESH" or not obj.is_editable:
        raise ValueError(f"Expected an editable ground mesh named {name}")
    if any(o != obj and o.get("physics_ground") for o in bpy.context.scene.objects):
        raise ValueError("Another object is already a ground plane")

    class CABINET_USD_ground_hook(bpy.types.USDHook):
        bl_idname = "CABINET_USD_ground_hook"
        bl_label = "Static ground for Isaac Sim"

        @staticmethod
        def on_export(export_context):
            for message in author_ground(export_context.get_stage()):
                print(message)
            return True

    for old in bpy.types.USDHook.__subclasses__():
        if old.is_registered and getattr(old, "bl_idname", None) == CABINET_USD_ground_hook.bl_idname:
            bpy.utils.unregister_class(old)
    bpy.utils.register_class(CABINET_USD_ground_hook)
    if not bpy.app.background:
        bpy.ops.ed.undo_push(message="Before ground tags")
    for key, default in GROUND_DEFAULTS.items():
        if key not in obj:
            obj[key] = default
    if not bpy.app.background:
        bpy.ops.ed.undo_push(message="Isaac Sim ground tags")
    print(obj.name, {key: obj[key] for key in GROUND_DEFAULTS})


def author_stage(stage, args):
    meters_per_unit = UsdGeom.GetStageMetersPerUnit(stage)
    kilograms_per_unit = UsdPhysics.GetStageKilogramsPerUnit(stage)
    if not (math.isfinite(meters_per_unit) and meters_per_unit > 0
            and math.isfinite(kilograms_per_unit) and kilograms_per_unit > 0):
        raise ValueError("USD 舞台的长度或质量单位无效")
    cabinets = [prim for prim in stage.Traverse()
                if property_value(prim, args.namespace, "cabinet_tag") is not None]
    floors = author_ground(stage, args.namespace)
    if not cabinets and not floors:
        raise ValueError(f"没有找到带 {args.namespace}:cabinet_tag 的柜子，检查 Blender 导出自定义属性选项")
    return floors + [author_cabinet(stage, cabinet, args, meters_per_unit, kilograms_per_unit)
            for cabinet in cabinets]


def process_file(source, output, args):
    source = source.resolve(strict=True)
    output = output.resolve()
    if source.parent != output.parent or source.suffix.lower() != output.suffix.lower():
        raise ValueError("输出须与输入位于同一目录、使用同一扩展名，以保留相对贴图和引用路径")
    if output.exists():
        raise FileExistsError(f"输出已存在：{output}")

    fd, name = tempfile.mkstemp(prefix=".cabinet_physics_", suffix=source.suffix, dir=source.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        shutil.copyfile(source, temporary)
        stage = Usd.Stage.Open(str(temporary))
        if stage is None:
            raise ValueError(f"打不开 USD：{source}")
        summaries = author_stage(stage, args)
        if not stage.GetRootLayer().Save():
            raise OSError(f"保存失败：{output}")
        del stage
        if os.name == "nt":
            temporary.rename(output)
        else:
            # 发布完整文件，两个进程同时导出时也不会覆盖已有结果。
            os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    print(output)
    for summary in summaries:
        print(f"  {summary}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="Blender 导出的 .usd、.usda 或 .usdc")
    parser.add_argument("-o", "--output", type=Path, help="单个输入时指定同目录输出，默认 <原名>_physics")
    parser.add_argument("--namespace", default="userProperties", help="Blender USD 自定义属性命名空间")
    parser.add_argument("--base", choices=("fixed", "floating"), help="覆盖柜子的底座标签，未标记时按固定底座处理")
    parser.add_argument("--base-mass-kg", type=float, help="柜体固定部件总质量")
    parser.add_argument("--door-mass-kg", type=float, help="每扇门的质量")
    parser.add_argument("--drawer-mass-kg", type=float, help="每个抽屉的质量")
    args = parser.parse_args()
    if args.output and len(args.inputs) != 1:
        parser.error("--output 只用于单个输入文件")
    for value in (args.base_mass_kg, args.door_mass_kg, args.drawer_mass_kg):
        if value is not None and not (math.isfinite(value) and value > 0):
            parser.error("质量必须为有限正数")
    failed = False
    for source in args.inputs:
        output = args.output or source.with_stem(f"{source.stem}_physics")
        try:
            if source.suffix.lower() not in (".usd", ".usda", ".usdc"):
                raise ValueError("输入须为 .usd、.usda 或 .usdc")
            process_file(source, output, args)
        except (ValueError, OSError, Tf.ErrorException) as exc:
            print(f"{source}：{exc}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())

