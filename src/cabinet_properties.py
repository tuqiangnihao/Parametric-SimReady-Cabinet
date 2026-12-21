"""柜子 BOM、材质与关节预设，供 applymodifier.py 和 author_physics.py 使用。"""

from collections import Counter
import re


# 供仿真调节的初值。
# 静摩擦、动摩擦、恢复系数。
PHYSICS_MATERIALS = {
    "cabinet_ground_contact": (0.50, 0.40, 0.0),
    "cabinet_metal_contact": (0.35, 0.25, 0.0),
    "cabinet_plastic_contact": (0.40, 0.30, 0.0),
}

# 滑轨用空抽屉重量乘以等效阻力系数，门合页用整扇门的估算阻力矩。
DRAWER_SLIDE_RESISTANCE_COEFFICIENTS = (0.003, 0.002)
DOOR_HINGE_RESISTANCE_NM = (0.05, 0.03)
STANDARD_GRAVITY = 9.81

CONTACT_REGION_ATTRIBUTE = "cabinet_contact_region"
CONTACT_REGION_MATERIALS = {1: "cabinet_metal_contact", 2: "cabinet_plastic_contact"}

NONVISUAL_MATERIALS = {
    "painted_steel": ("steel", "paint", ("none",)),
    "steel": ("steel", "none", ("none",)),
    "aluminum": ("aluminum", "none", ("none",)),
    "plastic": ("plastic", "none", ("none",)),
    "rubber": ("rubber", "none", ("none",)),
    "clear_glass": ("clear_glass", "none", ("visually_transparent",)),
}

EXCLUDED_ROLES = {"divider", "bottom", "slide", "slide_block"}
COLLIDER_SUFFIX = "_collider"
CABINET_SIZE = re.compile(r"Cab_(\d+)_(\d+)_(\d+)(?:\.\d+)?$")
SUPPORT_PART = re.compile(r"_(?:Foot|Caster)_\d+$", re.IGNORECASE)


def is_drawer_block_collider(name):
    return re.search(r"(?:^|_)Block(?:_.+)?_collider(?:[._]\d+)?$", name, re.IGNORECASE) is not None


def part_name(obj):
    # Blender 多个无 tag 柜子、以及基于带序号物体创建的 collider 都会出现 .001。
    return re.sub(r"\.\d+(?=_collider(?:\.\d+)?$|$)", "", obj.name, flags=re.IGNORECASE)


def surface_id(material_name):
    name = re.sub(r"\.\d+$", "", material_name.casefold())
    if "glass" in name:
        return "clear_glass"
    if "rubber" in name:
        return "rubber"
    if "plastic" in name:
        return "plastic"
    if "aluminum" in name or name.startswith("m_alu"):
        return "aluminum"
    if "paint" in name or name in {"m_steel", "m_steel_structure", "m_steel_inner"}:
        return "painted_steel"
    if "steel" in name or "zinc" in name:
        return "steel"
    return None


def surface_slots(obj):
    return [surface_id(slot.material.name) if slot.material else None for slot in obj.material_slots]


def hardware_contact_regions(obj):
    attribute = obj.data.attributes.get(CONTACT_REGION_ATTRIBUTE)
    if attribute is not None and attribute.domain == "FACE" and attribute.data_type == "INT":
        previous_regions = {item.value for item in attribute.data}
    else:
        previous_regions = set()
    profiles = surface_slots(obj)
    region_by_slot = [
        1 if profile in {"steel", "painted_steel", "aluminum"} else
        2 if profile in {"plastic", "rubber"} else 0
        for profile in profiles
    ]
    regions = [
        region_by_slot[face.material_index] if face.material_index < len(profiles) else 0
        for face in obj.data.polygons
    ]
    used_regions = set(regions)
    expected_regions = set(CONTACT_REGION_MATERIALS)
    if used_regions == expected_regions:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
            attribute = obj.data.attributes.get(CONTACT_REGION_ATTRIBUTE)
        if attribute is not None and (attribute.domain != "FACE" or attribute.data_type != "INT"):
            obj.data.attributes.remove(attribute)
            attribute = None
        if attribute is None:
            attribute = obj.data.attributes.new(CONTACT_REGION_ATTRIBUTE, "INT", "FACE")
        attribute.data.foreach_set("value", regions)
    elif previous_regions != expected_regions:
        if "physics_contact_regions" in obj:
            del obj["physics_contact_regions"]
        if 0 in used_regions:
            print(f"{obj.name} 有未识别的接触面材质，使用原有接触预设。")
        return False

    # 共用烘焙材质之后，已有的逐面属性仍保留原来的材料分区。
    obj["physics_contact_regions"] = True
    if "physics_material_id" in obj:
        del obj["physics_material_id"]
    return True


def visible_surface(obj, role):
    if role in {"post", "rail", "drawer_center_profile"}:
        return "aluminum"
    if role == "door_window":
        return "clear_glass"
    slots = surface_slots(obj)
    indices = {p.material_index for p in obj.data.polygons}
    profiles = {slots[i] if i < len(slots) else None for i in indices}
    if len(profiles) == 1:
        return profiles.pop()
    return None


def part_mass_kg(part, layout, window_areas):
    meta = part["meta"]
    role = meta["role"]
    catalog, rules = layout.catalog, layout.rules
    w, d, h = part["size"]
    code = meta.get("part_no")
    if role == "foot":
        return next((f["mass"] for f in catalog.FOOT_SIZES
                     if code == f"WAD72-D{f['D']}-M{f['M']}-L{round(f['L'] * 1000)}"), None)
    if role == "caster":
        return next((c["mass"] for c in catalog.CASTERS if c["code"] == code), None)
    if role == "handle":
        return next((item["mass"] for item in (*catalog.DOOR_HANDLES, *catalog.DRAWER_HANDLES)
                     if item.get("code", f"XAH71-{round(item['L'] * 1000)}") == code), None)
    if part["kind"] == "profile":
        section = catalog.PROFILE_SERIES.get(meta.get("section"), {})
        kg_per_m = meta.get("mass_kg_per_m") or section.get("kg_per_m") or 1.25
        return max(w, d, h) * kg_per_m
    if role == "door_window":
        # BOM 按 2 mm 玻璃估算，视觉面片本身是零厚度。
        return w * h * 0.002 * 2500.0
    if role == "door":
        sheet = rules.DIM["sheet_t"]["value"]
        return rules.panel_mass(w, h) - rules.steel_mass(window_areas.get(part["id"], 0.0), 1, sheet)
    if role == "drawer_face":
        return rules.panel_mass(w, h)
    if role == "drawer_box":
        return rules.panel_mass(w, d) + rules.panel_mass(w + 2 * d, h)
    if part["kind"] == "panel":
        length, width, _ = sorted(part["size"], reverse=True)
        return rules.panel_mass(length, width)
    # 未有单件重量的五金，以 BOM 估算值计入；合页的两半分别归属对应刚体。
    return {"hinge": 0.05, "hinge_base": 0.05, "lock": 0.08}.get(role)


def write_cabinet_properties(collection, meshes, layout):
    roots = [obj for obj in collection.all_objects if "cabinet_tag" in obj]
    if len(roots) != 1:
        return
    root = roots[0]
    size = root.get("cabinet_dimensions_m")
    if size is None:
        match = CABINET_SIZE.fullmatch(collection.name)
        if match is None:
            print(f"{collection.name} 的集合名不含柜体规格，未自动填写质量和材质。")
            return
        size = tuple(int(v) / 100 for v in match.groups())
    result = layout.build_layout(*size, name_tag=root["cabinet_tag"],
                                 door_ratio=root.get("cabinet_door_ratio"))
    if not result["ok"]:
        print(f"{collection.name} 的规格无法从 BOM 读取，未自动填写质量和材质。")
        return
    parts = {p["id"]: p for p in result["parts"]}
    window_areas = {p["meta"]["joint_child"]: p["size"][0] * p["size"][2]
                    for p in parts.values() if p["meta"]["role"] == "door_window"}
    bodies = {o for o in root.children if o.get("physics_role") == "articulation_base" or "joint_type" in o}
    totals = Counter()
    counts = Counter()
    unresolved = []
    mass_unresolved = []
    supports = 0
    for obj in meshes:
        if obj.type != "MESH":
            continue
        name = part_name(obj)
        is_collider = name.casefold().endswith(COLLIDER_SUFFIX)
        source_name = name[:-len(COLLIDER_SUFFIX)] if is_collider else name
        part = parts.get(source_name)
        role = part["meta"]["role"] if part else None
        if is_collider:
            if role == "slide_block" or is_drawer_block_collider(name):
                if "physics_material_id" in obj:
                    del obj["physics_material_id"]
            elif role == "drawer_box" and "collision_approximation" in obj:
                obj["physics_material_id"] = "cabinet_metal_contact"
                counts["physics"] += 1
            continue
        if role in EXCLUDED_ROLES or "_Drawer_Slide_" in name:
            continue
        profile = visible_surface(obj, role)
        if profile:
            obj["nonvisual_material_id"] = profile
            counts["nonvisual"] += 1
        elif obj.data.polygons and "nonvisual_material_id" not in obj:
            unresolved.append(obj.name)
        if "collision_approximation" in obj and role != "drawer_box":
            if (role == "lock" or (role == "handle" and "_Door_" in name)) and hardware_contact_regions(obj):
                counts["contact_regions"] += 1
            elif SUPPORT_PART.search(name):
                obj["physics_material_id"] = "cabinet_ground_contact"
                supports += 1
            else:
                obj["physics_material_id"] = ("cabinet_plastic_contact"
                                              if profile in {"plastic", "rubber"} else "cabinet_metal_contact")
            counts["physics"] += 1
        mass = part_mass_kg(part, layout, window_areas) if part else None
        if mass is None:
            if name.endswith("_Profiles_Cab"):
                mass = 0.01 * sum(p["meta"]["role"] == "post" for p in parts.values())
            else:
                mass_unresolved.append(obj.name)
                continue
        obj["mass_kg"] = round(mass, 6)
        owner = obj.parent
        while owner is not None and owner not in bodies:
            owner = owner.parent
        if owner is not None:
            totals[owner] += mass
        counts["mass"] += 1

    if supports:
        root["physics_base_mode"] = "floating"
    for body, mass in totals.items():
        body["mass_kg"] = round(mass, 6)
    for body in bodies:
        joint_type = body.get("joint_type")
        if joint_type == "revolute":
            static, dynamic = DOOR_HINGE_RESISTANCE_NM
        elif joint_type == "prismatic":
            if totals[body] <= 0:
                print(f"{body.name} 缺少抽屉质量，未填写滑轨阻力。")
                continue
            weight = totals[body] * STANDARD_GRAVITY
            static, dynamic = (coefficient * weight for coefficient in DRAWER_SLIDE_RESISTANCE_COEFFICIENTS)
        else:
            continue
        body["joint_static_friction_effort_si"] = round(static, 6)
        body["joint_dynamic_friction_effort_si"] = round(dynamic, 6)
        counts["joint_resistance"] += 1

    print(f"柜体标签：{counts['physics']} 个物理材质、{counts['nonvisual']} 个非视觉材质、"
          f"{counts['mass']} 个零件质量、{len(totals)} 个刚体质量、"
          f"{counts['joint_resistance']} 个关节阻力。")
    if counts["contact_regions"]:
        print(f"{counts['contact_regions']} 个门把手或锁已按金属和塑料标注接触区域。")
    if unresolved:
        print("混合材质或无法识别的非视觉材质（待标注）：" + "、".join(sorted(unresolved)))
    if mass_unresolved:
        print("BOM 中未匹配到单件质量：" + "、".join(sorted(mass_unresolved)))
