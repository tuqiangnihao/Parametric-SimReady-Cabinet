"""按输入宽、深、高（米）生成单柜零件和关节清单。"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import rules
import catalog

LOCAL = {
    "caster_h": 0.100,  # 选型失败时的占位高度
    "zone_ratio": 0.55,  # 门区占比
    "drawer_std_h": 0.200,
    "drawer_center_profile_y_offset": -0.006,
    "drawer_box_d": 0.500,
    "drawer_bottom_back_extension": 0.027,  # 向 +Y 延伸
    "front_panel_thickness_reduction": 0.004,
    "front_panel_y_offset": -0.0015,
    "door_window_min_width": 0.4055,
    "tall_upper_window_min_width": 0.450,
    "tall_all_windows_min_width": 0.520,
    "door_window_ratio": 0.70,
    "door_window_recess": 0.001,
    "slide_y_offset": 0.025,
    "slide_x_inset": 0.002,
    "door_open_deg": 100,
    "door_pivot_x_inset": 0.005438,
    "door_pivot_y_offset": -0.019437,
    "drawer_pull_ratio": 0.85,
    "handle_drawer_ratio": 0.35,
    "handle_door_ratio": 0.55,
    "handle_door_h_ratio": 0.30,
    "handle_edge_margin": 0.040,
    "handle_door_z_ratio": 0.50,
    "lock_z_ratio": 0.20,
    "handle_tube_d": 0.032,
    "divider_t": 0.018,
    "drawer_big_h": 0.250,
    "door_h_min": 0.300,
    "door_band_max": 1.100,  # 分节上限，独立于增设合页的高度阈值
}


def P(pid, kind, size, pos, *, xy_precision=4, z_precision=4, size_precision=4, **meta):
    """生成以几何中心定位的零件条目。"""
    return {
        "id": pid,
        "kind": kind,
        "size": [round(v, size_precision) for v in size],
        "pos": [round(pos[0], xy_precision), round(pos[1], xy_precision), round(pos[2], z_precision)],
        "meta": meta,
    }


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _basis(z_axis, x_hint):
    """构造型材基向量，Z 沿长度，X 朝截面特征面。"""
    z = _unit(z_axis)
    d = x_hint[0] * z[0] + x_hint[1] * z[1] + x_hint[2] * z[2]
    x = (x_hint[0] - d * z[0], x_hint[1] - d * z[1], x_hint[2] - d * z[2])
    if sum(c * c for c in x) < 1e-9:
        x = (1.0, 0.0, 0.0) if abs(z[0]) < 0.9 else (0.0, 1.0, 0.0)
        d = x[0] * z[0] + x[1] * z[1] + x[2] * z[2]
        x = (x[0] - d * z[0], x[1] - d * z[1], x[2] - d * z[2])
    x = _unit(x)
    y = (z[1] * x[2] - z[2] * x[1],
         z[2] * x[0] - z[0] * x[2],
         z[0] * x[1] - z[1] * x[0])
    return [[round(c, 6) for c in x], [round(c, 6) for c in y], [round(c, 6) for c in z]]


def _steel_mass(parts):
    """粗略钢材质量：型材按最长边×1.25kg/m，钣金按最大两面×板厚×密度×系数。"""
    m = 0.0
    for p in parts:
        s = sorted(p["size"], reverse=True)
        if p["kind"] == "profile":
            m += p["meta"].get("mass_kg_per_m", 1.25) * s[0]
        elif p["meta"].get("role") == "drawer_box":
            w, d, h = p["size"]
            # 一张板折成底、背和两侧，按四个有效面估算质量。
            m += rules.panel_mass(w, d) + rules.panel_mass(w + 2 * d, h)
        elif p["kind"] in ("panel", "door"):
            m += rules.panel_mass(s[0], s[1])
    return m


def _door_has_window(mode, panel_w, band, n_band):
    """使用单扇门板宽度（米）判断，门从底部第 0 层向上编号。"""
    if mode == "all_door":
        threshold = ("tall_upper_window_min_width" if band == n_band - 1
                     else "tall_all_windows_min_width")
        return panel_w >= LOCAL[threshold]
    return mode == "door_top" and panel_w >= LOCAL["door_window_min_width"]


def build_unit(w, d, h, tag="", x_off=0.0, *, door_ratio=None):
    """生成单柜清单，将选型失败记录到 errors。"""
    DIM = {k: v["value"] for k, v in rules.DIM.items()}
    post, panel_t = DIM["post"], DIM["panel_t"]
    gap_d, door_t = DIM["gap_door"], DIM["door_t"]
    gap_dr, face_t = DIM["gap_drawer"], DIM["drawer_face_t"]
    # 定位和五金仍使用名义板厚，减薄量只用于占位块尺寸。
    panel_reduction = LOCAL["front_panel_thickness_reduction"]
    panel_y_offset = LOCAL["front_panel_y_offset"]

    errors, decisions = [], []
    warnings = []
    parts, joints = [], []
    bom = {}

    inner_w, inner_d = w - 2 * post, d - 2 * post
    dc = rules.door_count(inner_w)
    if not dc["ok"]:
        errors.append(f"门：{dc['note']}")
    decisions.append(f"门：{dc['note']}")

    # 柜型与竖向分区
    prof = rules.profile(w, h, d)
    mode = prof["mode"]
    foot = catalog.pick_foot(w) if prof["base"] == "cup" else None
    caster = catalog.pick_caster(w) if prof["base"] == "caster" else None
    base = foot["install_h"] if foot else (caster["H"] if caster else LOCAL["caster_h"])
    usable_h = h - base
    avail_no_mid = usable_h - 2 * post
    avail_with_mid = avail_no_mid - post

    if mode == "all_door":
        rows = {"count": 0, "height": 0.0, "note": "全门柜，无抽屉"}
        drawer_total = 0.0
        door_area = avail_no_mid
    elif mode == "all_drawer":
        rows = rules.drawer_rows(avail_no_mid, LOCAL["drawer_std_h"])
        drawer_total = avail_no_mid
        door_area = 0.0
    else:  # door_top
        ratio = LOCAL["zone_ratio"] if door_ratio is None else door_ratio
        if not isinstance(ratio, (int, float)) or not 0 < ratio < 1:
            return {"ok": False, "errors": ["door_ratio must be between 0 and 1"], "decisions": decisions}
        rows = rules.drawer_rows(avail_with_mid * (1 - ratio),
                                 LOCAL["drawer_std_h"])
        drawer_total = rows["count"] * rows["height"]
        door_area = avail_with_mid - drawer_total

    if mode != "all_door" and rows["count"] == 0:
        errors.append(f"抽屉区：{rows['note']}")
        return {"ok": False, "errors": errors, "decisions": decisions}

    if mode != "all_drawer" and door_area < LOCAL["door_h_min"]:
        errors.append(f"门区只剩 {door_area:.3f}m，低于门最小高 {LOCAL['door_h_min']}m")
        return {"ok": False, "errors": errors, "decisions": decisions}

    if mode == "all_door":
        drawer_heights = []
    elif prof["drawer_pattern"] == "one_big" and rows["count"] >= 2:
        big = min(LOCAL["drawer_big_h"], drawer_total * 0.45)
        drawer_heights = [big] + [(drawer_total - big) / (rows["count"] - 1)] * (rows["count"] - 1)
    else:
        drawer_heights = [rows["height"]] * rows["count"]

    decisions.append(
        f"柜型：{prof['label']}（{mode}）｜底部：{prof['base_label']}｜"
        f"抽屉 {rows['count']} 格" +
        (f"（1 大 {drawer_heights[0] * 1000:.0f}mm + {rows['count'] - 1} 小）"
         if prof["drawer_pattern"] == "one_big" and drawer_heights else "") +
        f"｜门区 {door_area:.3f}m")

    n_door = dc["count"] if mode != "all_drawer" else 0
    z_bottom_rail = base + post / 2
    z_drawer0 = base + post
    has_mid_rail = (mode == "door_top")
    z_mid_rail = z_drawer0 + drawer_total + post / 2 if has_mid_rail else None
    z_door0 = (z_mid_rail + post / 2 + gap_d) if has_mid_rail \
        else (z_drawer0 + drawer_total + gap_d)
    door_h = max(0.0, door_area - 2 * gap_d)

    # 框架
    px, py = w / 2 - post / 2, d / 2 - post / 2
    span = inner_w
    prof_post = catalog.pick_profile(usable_h, span, kind="post")
    prof_rail = catalog.pick_profile(span, span, kind="rail")
    if prof_post is None or prof_rail is None:
        errors.append(f"型材：跨度 {span:.3f}m 或无对应截面（post/rail）")
    bom["profile_post"] = prof_post["code"] if prof_post else None
    bom["profile_rail"] = prof_rail["code"] if prof_rail else None
    bom["profile_link"] = prof_post["link"] if prof_post else None
    bom["profile_rail_link"] = prof_rail["link"] if prof_rail else None

    post_corners = ((-1, -1), (1, -1), (-1, 1), (1, 1))
    post_centers = []
    for i, (sx, sy) in enumerate(post_corners):
        cx, cy = x_off + sx * px, sy * py
        post_centers.append((cx, cy))
        theta = math.radians(math.degrees(math.atan2(sy, sx)) - 45.0)
        x_hint = (math.cos(theta), math.sin(theta), 0.0)
        parts.append(P(f"SM_Cab{tag}_Post_{i+1}", "profile",
                       (post, post, usable_h),
                       (cx, cy, base + usable_h / 2), xy_precision=6, z_precision=6, size_precision=6,
                       part_no=bom["profile_post"] or "NO_PROFILE",
                       material="M_Alu", role="post",
                       section=prof_post["series"] if prof_post else None,
                       feature=prof_post["feature"] if prof_post else None,
                       basis=_basis((0, 0, 1), x_hint)))

    rail_z = {"Bottom": z_bottom_rail, "Top": h - post / 2}
    if has_mid_rail:
        rail_z["Mid"] = z_mid_rail
    # 横梁开孔面朝柜内。
    rail_len_x, rail_len_y = inner_w, inner_d
    rail_code_x = prof_rail["code"] if prof_rail else "NO_PROFILE"
    rail_code_y = (prof_rail["series"] + f"-L{int(round(rail_len_y * 1000 / 10.0)) * 10}"
                   if prof_rail else "NO_PROFILE")
    rail_section = prof_rail["series"] if prof_rail else None
    rails = (
        ("F", x_off, -py, rail_len_x, rail_code_x, (1, 0, 0), (0, 1, 0)),
        ("B", x_off, py, rail_len_x, rail_code_x, (1, 0, 0), (0, -1, 0)),
        ("L", x_off - px, 0, rail_len_y, rail_code_y, (0, 1, 0), (1, 0, 0)),
        ("R", x_off + px, 0, rail_len_y, rail_code_y, (0, 1, 0), (-1, 0, 0)),
    )
    for lvl, z in rail_z.items():
        for suffix, x, y, length, code, axis, inward in rails:
            parts.append(P(f"SM_Cab{tag}_Rail_{lvl}_{suffix}", "profile",
                           (post, post, length), (x, y, z),
                           xy_precision=6, z_precision=6, size_precision=6,
                           part_no=code, material="M_Alu", role="rail",
                           section=rail_section, feature="开孔面", feature_dir="内侧",
                           basis=_basis(axis, inward)))

    # 板件与层板
    panel_h = avail_no_mid
    parts.append(P(f"SM_Cab{tag}_Panel_Back", "panel",
                   (inner_w, panel_t, panel_h), (x_off, py - panel_t / 2, base + usable_h / 2),
                   material="M_Steel_Inner", role="back"))
    parts.append(P(f"SM_Cab{tag}_Panel_Left", "panel",
                   (panel_t, inner_d, panel_h), (x_off - px + panel_t / 2, 0, base + usable_h / 2),
                   material="M_Steel", role="side"))
    parts.append(P(f"SM_Cab{tag}_Panel_Right", "panel",
                   (panel_t, inner_d, panel_h), (x_off + px - panel_t / 2, 0, base + usable_h / 2),
                   material="M_Steel", role="side"))
    parts.append(P(f"SM_Cab{tag}_Panel_Top", "panel",
                   (inner_w, inner_d, panel_t), (x_off, 0, h - post / 2 - panel_t / 2),
                   material="M_Steel", role="top"))
    bottom_panel_z = base + post + panel_t / 2 - 0.033
    parts.append(P(f"SM_Cab{tag}_Panel_Bottom", "panel",
                   (inner_w, inner_d, panel_t), (x_off, 0, bottom_panel_z),
                   material="M_Steel", role="bottom"))

    shelf_t = 0.018
    shelf_bottom_size = (inner_w, inner_d, shelf_t)
    shelf_size = (shelf_bottom_size[0], shelf_bottom_size[1] - 0.004, shelf_bottom_size[2] - 0.004)
    if has_mid_rail:
        bottom_shelf_z = z_mid_rail + (post - shelf_t) / 2 + 0.002
        parts.append(P(f"SM_Cab{tag}_Shelf_Bottom", "panel",
                       shelf_bottom_size, (x_off, 0.0, bottom_shelf_z),
                       material="M_Steel", role="shelf"))
        decisions.append("门区底板：封住门区与抽屉区之间的开口")
    for k in range(prof["shelves"]):
        sz = z_door0 + door_h * (k + 1) / (prof["shelves"] + 1)
        parts.append(P(f"SM_Cab{tag}_Shelf_{k+1}", "panel",
                       shelf_size, (x_off, 0.0, sz),
                       material="M_Steel", role="shelf"))
    if prof["shelves"]:
        decisions.append(f"层板：门内 {prof['shelves']} 块（均布）")

    # 柜门与五金
    door_w, side_gap = dc["each"], dc["gap"]
    door_y = -d / 2 + post / 2 + door_t / 2 + 0.004
    band_max = LOCAL["door_band_max"]
    n_band = max(1, int(math.ceil(door_area / band_max))) if n_door else 0
    band_h = door_area / n_band if n_band else 0.0
    if n_door and n_band > 1:
        decisions.append(f"门：门区 {door_area:.3f}m 超过单扇上限 {band_max}m → 上下分 {n_band} 节")

    lock_mounts = []
    for b in range(n_band):
        band_z0 = z_door0 + b * band_h
        band_door_h = band_h - 2 * gap_d
        band_c = band_z0 + band_h / 2
        for i in range(n_door):
            side = "S" if n_door == 1 else ("L" if i == 0 else "R")
            sfx = f"{side}{b + 1}" if n_band > 1 else side
            dirn = 1 if (n_door == 1 or side == "L") else -1
            hinge_x = x_off - dirn * (inner_w / 2 - side_gap)
            cx = hinge_x + dirn * (door_w / 2)
            hinge_anchor = [
                round(hinge_x + dirn * LOCAL["door_pivot_x_inset"], 6),
                round(door_y + LOCAL["door_pivot_y_offset"], 6),
                round(band_z0, 4),
            ]

            # 把手与锁靠自由边。
            handle_x = cx + dirn * (door_w / 2 - LOCAL["handle_edge_margin"])
            if abs(handle_x - hinge_x) < door_w * 0.6:
                warnings.append(f"{sfx} 门把手距铰链太近（{abs(handle_x - hinge_x):.3f}m），应在自由边")
            door_id = f"SM_Cab{tag}_Door_{sfx}"
            # 双门每节只在右门装锁。
            if n_door == 1 or side == "R":
                lock_id = f"SM_Cab{tag}_Lock" if b == 0 and side == "R" else f"SM_Cab{tag}_Lock_{sfx}"
                lock_z = band_z0 + band_h * LOCAL["lock_z_ratio"]
                lock_mounts.append((lock_id, door_id, handle_x, lock_z))

            door_part = P(door_id, "door",
                          (door_w, door_t - panel_reduction, band_door_h),
                          (cx, door_y + panel_y_offset, band_c),
                          material="M_Steel", role="door",
                          hinge=hinge_anchor.copy())
            parts.append(door_part)
            panel_w, panel_t_y, panel_h = door_part["size"]
            has_window = _door_has_window(mode, panel_w, b, n_band)
            if has_window:
                x, y, z = door_part["pos"]
                ratio = LOCAL["door_window_ratio"]
                front = y - panel_t_y / 2 + LOCAL["door_window_recess"]
                parts.append(P(f"{door_id}_Window", "window",
                               (panel_w * ratio, 0.0, panel_h * ratio), (x, front, z),
                               xy_precision=6, size_precision=6,
                               material="M_glass", role="door_window", joint_child=door_id))
            hy = -d / 2 + post / 2 - 0.030
            door_target = max(door_w * LOCAL["handle_door_ratio"],
                              band_door_h * LOCAL["handle_door_h_ratio"])
            hd = catalog.pick_handle(door_target, max_len=band_door_h - 0.20, kind="door")
            if hd is None:
                errors.append(f"门拉手：门宽 {door_w:.3f}m 放不下任何档位")
            # H 量到拉手外缘，定位握管中心时扣除管半径。
            h_face_y = -d / 2 + post / 2 + 0.004              # 门板外表面
            tube_d = LOCAL["handle_tube_d"]
            h_depth = (hd["H"] if hd else 0.0805) - tube_d / 2
            hy = h_face_y - h_depth
            handle_z = band_z0 + band_h * LOCAL["handle_door_z_ratio"]
            parts.append(P(f"SM_Cab{tag}_Door_{sfx}_Handle", "std_part",
                           (tube_d, tube_d, hd["len"] if hd else 0.192),
                           (handle_x, hy, handle_z),
                           part_no=hd["code"] if hd else "NO_HANDLE",
                           material="M_Hardware_Black", role="handle",
                           L=hd["len"] if hd else 0.192,
                           side=dirn,          # +1 左门 / −1 右门：把手朝向（自由边方向）
                           handle_variant=0 if has_window else 1,
                           L1=hd["L1"] if hd else None,
                           H=hd["H"] if hd else None,
                           tube_d=tube_d,
                           mount="2-M8 深15",
                           evidence=(hd["evidence"] if hd else "")))
            bom["handle_door"] = hd["code"] if hd else None
            bom["handle_door_link"] = hd["link"] if hd else None

            door_m = rules.panel_mass(door_w, band_door_h)
            hc = rules.hinge_count(door_m, band_door_h)
            hg = catalog.pick_hinge(door_m)
            if hg is None:
                errors.append(f"合页：门重 {door_m:.1f}kg 超出单只承重")
            bom["hinge"] = f'{hg["code"]}×{hc["count"]}' if hg else None
            bom["hinge_link"] = hg["link"] if hg else None
            for k in range(hc["count"]):
                pitch = hg["hole_pitch"] if hg else 0.032
                span_h = max(0.02, band_door_h - 2 * 0.08)
                n_gap = max(1, hc["count"] - 1)
                hz = band_z0 + 0.08 + span_h * k / n_gap
                hinge_id = f"{door_id}_Hinge_{k+1}"
                hinge_size = (0.030, 0.060, 0.070)
                hinge_pos = (*hinge_anchor[:2], hz)
                hinge_meta = {"part_no": hg["code"] if hg else "NO_HINGE",
                              "material": "M_Zinc", "hole_pitch": pitch, "side": dirn}
                parts.append(P(hinge_id, "std_part", hinge_size, hinge_pos, xy_precision=6,
                               role="hinge", joint_child=door_id, **hinge_meta))
                parts.append(P(f"{hinge_id}_Base", "std_part", hinge_size, hinge_pos, xy_precision=6,
                               role="hinge_base", **hinge_meta))
            joints.append({
                "name": f"J_Door_{sfx}",
                "type": "revolute",
                "parent": f"SM_Cab{tag}_Root",
                "child": door_id,
                # 正角度让自由边朝柜前方（−Y）转动。
                "axis": [0.0, 0.0, -1.0 * dirn],
                "anchor": hinge_anchor,
                "limit": [0, LOCAL["door_open_deg"]],
                "unit": "deg",
                "note": hc["note"],
            })

    # 抽屉超宽时加中撑，分两列。
    draw_total_w = inner_w - 2 * gap_dr
    dwmax = rules.LIMITS["drawer_w_max"]["value"]
    divider_t = LOCAL["divider_t"]
    n_col = 2 if (mode != "all_door" and draw_total_w > dwmax + 1e-9) else 1

    face_y = -d / 2 + post / 2 + face_t / 2
    if n_col == 2:
        col_w = (draw_total_w - divider_t - 2 * gap_dr) / 2
        cols = [("L", x_off - draw_total_w / 2 + col_w / 2),
                ("R", x_off + draw_total_w / 2 - col_w / 2)]
        parts.append(P(f"SM_Cab{tag}_Divider", "panel",
                       (divider_t, inner_d - 0.04, drawer_total),
                       (x_off, 0.0, z_drawer0 + drawer_total / 2),
                       material="M_Steel", role="divider"))
        center_section = 0.020
        front_y = face_y + panel_y_offset - (face_t - panel_reduction) / 2
        center_y = front_y + center_section / 2 + LOCAL["drawer_center_profile_y_offset"]
        parts.append(P(f"SM_Cab{tag}_Drawer_Center_Profile", "profile",
                       (center_section, center_section, drawer_total),
                       (x_off, center_y, z_drawer0 + drawer_total / 2),
                       z_precision=6, size_precision=6,
                       material="M_Alu", role="drawer_center_profile",
                       part_no="AOB05-2020H", mass_kg_per_m=0.55))
        decisions.append(
            f"抽屉宽 {draw_total_w:.3f}m 超上限 {dwmax}m → 加中撑，分两列"
            f"（每列 {col_w:.3f}m，隔板 {divider_t * 1000:.0f}mm）")
    else:
        col_w = draw_total_w
        cols = [("", x_off)]

    box_d = min(inner_d - 0.03, LOCAL["drawer_box_d"])
    back_extension = LOCAL["drawer_bottom_back_extension"]
    sl = None
    travel = 0.0
    if drawer_heights:
        travel_need = round(box_d * LOCAL["drawer_pull_ratio"], 3)
        # 仿真按空载选轨，安装长度最多比盒深多 20 mm。
        sl = catalog.pick_slide(travel_need, box_d + 0.02)
        if sl is None:
            errors.append(f"滑轨：行程需求 {travel_need:.3f}m / 可用深度 {box_d:.3f}m 无对应型号")
        travel = sl["travel"] if sl else travel_need
    bom["slide"] = sl["code"] if sl else None
    bom["slide_link"] = sl["link"] if sl else None
    drawer_limit = min(round(box_d, 3), travel)
    limit_note = f"限位取盒深 {box_d:.3f}m；滑轨行程 {travel:.3f}m 有富余但不采用"
    if round(box_d, 3) > travel and drawer_heights:
        limit_note = f"限位取滑轨行程 {travel:g}m"
        if sl:
            warnings.append(f"滑轨 {sl['code']} 行程 {travel:g}m 小于盒深 {box_d:.3f}m，已限制抽屉行程")

    box_y = -d / 2 + post / 2 + box_d / 2 + 0.01
    for ctag, col_x in cols:
        z_cursor = z_drawer0
        for i, dh in enumerate(drawer_heights):
            idx = f"{ctag}{i + 1}" if ctag else f"{i + 1}"
            zc = z_cursor + dh / 2
            face_h = dh - gap_dr
            z_cursor += dh
            parts.append(P(f"SM_Cab{tag}_Drawer_{idx}_Face", "drawer",
                           (col_w, face_t - panel_reduction, face_h),
                           (col_x, face_y + panel_y_offset, zc),
                           material="M_Steel", role="drawer_face",
                           slide=[0, -1, 0], travel=travel))
            # Bottom 是整块折弯件，从底板下表面定位。
            side_h = round(face_h * 0.85, 4)
            box_center_y = round(box_y, 4) + back_extension / 2
            box_floor_z = round(zc - face_h / 2 + 0.02, 4) - 0.002
            box_center_z = box_floor_z + side_h / 2
            parts.append(P(f"SM_Cab{tag}_Drawer_{idx}_Bottom", "panel",
                           (col_w - 0.02, box_d + back_extension, side_h),
                           (col_x, box_center_y, box_center_z), z_precision=6,
                           material="M_Steel_Inner", role="drawer_box",
                           side_h_mm=round(side_h * 1000, 1)))
            drawer_id = f"SM_Cab{tag}_Drawer_{idx}"
            slide_size = (0.008, sl["length"] if sl else box_d * 0.95, 0.027)
            for side, direction in (("L", -1), ("R", 1)):
                slide_pos = (col_x + direction * (col_w / 2 - LOCAL["slide_x_inset"]),
                             box_y + LOCAL["slide_y_offset"], zc - 0.03)
                parts.append(P(f"SM_Cab{tag}_Drawer_Slide_{side}_{idx}", "std_part",
                               slide_size, slide_pos, part_no=sl["code"] if sl else "NO_SLIDE",
                               material="M_Zinc", role="slide", side=side))
                parts.append(P(f"SM_Cab{tag}_Drawer_Block_{idx}_{side}", "std_part",
                               slide_size, slide_pos, material="M_Zinc", role="slide_block",
                               side=side, joint_child=drawer_id))
            hdr = catalog.pick_handle(col_w * LOCAL["handle_drawer_ratio"],
                                      max_len=col_w - 0.10, kind="drawer")
            if hdr is None:
                errors.append(f"抽屉拉手：抽屉宽 {col_w:.3f}m 放不下任何档位")
            bom["handle_drawer"] = hdr["code"] if hdr else None
            bom["handle_drawer_link"] = hdr["link"] if hdr else None
            bar = 0.028
            dr_face_y = face_y - face_t / 2                 # 抽屉面板外表面
            hdr_y = dr_face_y - (0.061 - bar / 2)           # 外表面 61 → 杆中心 47
            parts.append(P(f"SM_Cab{tag}_Drawer_{idx}_Handle", "std_part",
                           (hdr["len"] if hdr else 0.160, bar, bar),
                           (col_x, hdr_y, zc),
                           part_no=hdr["code"] if hdr else "NO_HANDLE",
                           material="M_Accent", role="handle",
                           L=hdr["len"] if hdr else 0.160,
                           L1=hdr.get("L1") if hdr else None,
                           L2=hdr.get("L2") if hdr else None,
                           H=0.061, bar=bar, mount="2-M8",
                           evidence=(hdr["evidence"] if hdr else "")))
            joints.append({
                "name": f"J_Drawer_{idx}",
                "type": "prismatic",
                "parent": f"SM_Cab{tag}_Root",
                # 关节按抽屉组挂接全部配件。
                "child": drawer_id,
                "axis": [0.0, -1.0, 0.0],
                "anchor": [round(col_x, 4), round(face_y, 4), round(zc, 4)],
                "limit": [0.0, drawer_limit],
                "unit": "m",
                "slide_travel": travel,
                "note": limit_note,
            })

    # 底脚与锁
    if prof["base"] == "cup":
        if foot is None:
            errors.append("脚杯：无对应型号")
        fd = (foot["D"] / 1000.0) if foot else 0.06
        for i, (cx, cy) in enumerate(post_centers, 1):
            parts.append(P(f"SM_Cab{tag}_Foot_{i}", "std_part",
                           (fd, fd, base),
                           (cx, cy, base / 2), z_precision=6,
                           part_no=foot["code"] if foot else "NO_FOOT",
                           material="M_Zinc", role="foot", origin_z=base,
                           D_mm=foot["D"] if foot else None,
                           L_mm=round(foot["L"] * 1000, 1) if foot else None,
                           M=foot["M"] if foot else None,
                           evidence=(foot["evidence"] if foot else "")))
        bom["base"] = foot["code"] if foot else "NO_FOOT"
        bom["base_link"] = foot["link"] if foot else None
    else:
        if caster is None:
            errors.append("脚轮：无对应型号")
        ca, cb = (caster["A"] if caster else 0.085), (caster["B"] if caster else 0.105)
        caster_x, caster_y = (w - ca) / 2, (d - cb) / 2
        for i, (sx, sy) in enumerate(post_corners, 1):
            parts.append(P(f"SM_Cab{tag}_Caster_{i}", "std_part",
                           (ca, cb, base),
                           (x_off + sx * caster_x, sy * caster_y, base / 2), z_precision=6,
                           part_no=caster["code"] if caster else "NO_CASTER",
                           material="M_Rubber", role="caster", origin_z=base,
                           D_mm=caster["D"] if caster else None,
                           load_kg=caster["load_kg"] if caster else None,
                           evidence=(caster["evidence"] if caster else "")))
        bom["caster"] = caster["code"] if caster else None
        bom["caster_link"] = caster["link"] if caster else None
        bom["base"] = caster["code"] if caster else "NO_CASTER"
        bom["base_link"] = caster["link"] if caster else None
    if lock_mounts:
        lk = catalog.pick_lock(rules.DIM["sheet_t"]["value"])
        if lk is None:
            errors.append("锁：钣金厚度无对应锁型号")
        bom["lock"] = lk["code"] if lk else None
        bom["lock_link"] = lk["link"] if lk else None
        lock_y = door_y - door_t / 2 - 0.006
        for lock_id, lock_door, lock_x, lock_z in lock_mounts:
            parts.append(P(lock_id, "std_part",
                           (0.028, 0.018, 0.028), (lock_x, lock_y, lock_z),
                           part_no=lk["code"] if lk else "NO_LOCK",
                           material="M_Hardware_Black", role="lock", joint_child=lock_door,
                           evidence=(lk["evidence"] if lk else "")))

    # 柜身板件按自身中心放大，柜底板和门区底板只调整高度。
    for part in parts:
        if (part["kind"] == "panel"
                and part["meta"]["role"] not in ("bottom", "drawer_box")
                and not part["id"].endswith("_Shelf_Bottom")):
            panel_scale = 1.02
            part["meta"]["panel_scale"] = panel_scale
            part["size"] = [round(dimension * panel_scale, 6) for dimension in part["size"]]

    stats = {
        "parts": len(parts),
        "joints": len(joints),
        "doors": n_door,
        "drawers": rows["count"],
        "drawer_h": round(max(drawer_heights) if drawer_heights else 0.0, 4),
        "mode": mode,
        "label": prof["label"],
        "base": bom.get("base") or prof["base_label"],
        "shelves": prof["shelves"],
        "inner_w": round(inner_w, 4),
        "mass_est_kg": round(_steel_mass(parts), 1),
        "bom": dict(bom),
    }
    return {"ok": not errors, "errors": errors, "decisions": decisions,
            "warnings": warnings, "parts": parts, "joints": joints, "stats": stats}


def build_layout(w, d, h, name_tag="", *, door_ratio=None):
    """校验尺寸范围并生成单柜装配。"""
    chk = rules.check_request(w, d, h)
    if not chk["ok"]:
        return {"ok": False, "errors": chk["errors"], "decisions": chk["decisions"],
                "w": w, "d": d, "h": h, "strategy": "reject",
                "units": [], "parts": [], "joints": []}

    w_use, d_use, h_use = chk["width"]["total"], chk["depth"], chk["height"]
    unit = build_unit(w_use, d_use, h_use, tag=name_tag, door_ratio=door_ratio)
    unit["w"] = w_use
    unit["x_off"] = 0.0
    return {
        "ok": unit["ok"],
        "errors": unit["errors"],
        "warnings": unit.get("warnings", []),
        "decisions": chk["decisions"] + unit["decisions"],
        "w": w_use, "d": d_use, "h": h_use,
        "strategy": "single",
        "door_ratio": door_ratio,
        "units": [unit],
        "parts": unit.get("parts", []),
        "joints": unit.get("joints", []),
    }


def print_one(res):
    if not res["ok"]:
        print("✗ 不能生成：")
        for e in res["errors"]:
            print("   ", e)
        return
    print(f"外形 {res['w']} × {res['d']} × {res['h']}   策略={res.get('strategy')}   "
          f"零件 {len(res['parts'])} 个，关节 {len(res['joints'])} 个\n")
    print("\n决策日志：")
    for x in res["decisions"]:
        print("   ·", x)
    if res.get("warnings"):
        print("\n警告：")
        for x in res["warnings"]:
            print("   ⚠", x)
    print("\n零件清单：")
    print(f"  {'ID':<32}{'kind':<9}{'size (m)':<24}{'件号':<24}{'pos (m)'}")
    print("  " + "-" * 118)
    for p in res["parts"]:
        sz = f"{p['size'][0]:.3f}×{p['size'][1]:.3f}×{p['size'][2]:.3f}"
        ps = f"({p['pos'][0]:.3f}, {p['pos'][1]:.3f}, {p['pos'][2]:.3f})"
        pn = p["meta"].get("part_no", "")
        print(f"  {p['id']:<32}{p['kind']:<9}{sz:<24}{(pn or '-'):<24}{ps}")
    print("\n关节表：")
    for j in res["joints"]:
        print(f"  {j['name']:<16}{j['type']:<10}axis={j['axis']}  "
              f"anchor={j['anchor']}  limit={j['limit']} {j['unit']}")


def run_all(as_json=None, as_csv=None):
    vs = rules.variants()
    print(f"标准规格：{len(vs)} 种\n")
    print(f"  {'#':<4}{'W':<7}{'D':<7}{'H':<7}{'结果':<8}{'零件':<6}{'关节':<6}{'门':<5}{'抽':<5}{'质量kg':<8}说明")
    print("  " + "-" * 104)

    ok_n = 0
    results = []
    for idx, v in enumerate(vs, 1):
        w, d, h = v["unit_width"], v["depth"], v["height"]
        res = build_layout(w, d, h)
        results.append(res)
        if res["ok"]:
            ok_n += 1
            st = res["units"][0]["stats"] if res["units"] else {}
            note = (res["decisions"][-1] if len(res["decisions"]) > 1 else "")
            if res.get("warnings"):
                note = "WARN " + res["warnings"][0]
            print(f"  {idx:<4}{w:<7.2f}{d:<7.2f}{h:<7.2f}{'OK':<8}"
                  f"{len(res['parts']):<6}{len(res['joints']):<6}"
                  f"{st.get('doors',''):<5}{st.get('drawers',''):<5}"
                  f"{st.get('mass_est_kg',''):<8}{note[:38]}")
        else:
            print(f"  {idx:<4}{w:<7.2f}{d:<7.2f}{h:<7.2f}{'FAIL':<8}{'-':<6}{'-':<6}"
                  f"{'-':<5}{'-':<5}{'-':<8}{'; '.join(res['errors'])[:44]}")

    print("  " + "-" * 104)
    print(f"\n  有效 {ok_n} 个 / 无效 {len(vs) - ok_n} 个 / 共 {len(vs)} 个")

    if as_json:
        os.makedirs(as_json, exist_ok=True)
        skipped = []
        for i, res in enumerate(results, 1):
            fn = os.path.join(as_json, f"cab_{i:02d}_{res['w']}x{res['d']}x{res['h']}.json")
            try:
                with open(fn, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=1)
            except PermissionError:
                skipped.append(os.path.basename(fn))
        print(f"  清单已存：{as_json}\\ （{len(results) - len(skipped)} 份）")
        if skipped:
            print(f"  被占用跳过 {len(skipped)} 份：{', '.join(skipped[:3])}…（关掉占用它的程序再跑）")

    if as_csv:
        import csv
        os.makedirs(os.path.dirname(as_csv) or ".", exist_ok=True)
        try:
            _write_csv(csv, results, as_csv)
        except PermissionError:
            alt = as_csv.replace(".csv", "_new.csv")
            _write_csv(csv, results, alt)
            print(f"  ⚠ {as_csv} 被占用（可能在 Excel 里开着），改写到了 {alt}")
            as_csv = alt
        print(f"  表格已存：{as_csv}（双击用 Excel 打开）")

    return results


CSV_HEADERS = [
    "序号", "宽m", "深m", "高m", "结果", "柜型", "底部", "层板", "零件数", "关节数",
    "门扇", "抽屉格", "抽屉高m", "质量kg(估)",
    "立柱型材", "横梁型材", "滑轨", "合页", "门拉手", "抽屉拉手", "脚轮", "锁",
    "型材链接", "横梁链接", "滑轨链接", "合页链接", "门拉手链接", "抽屉拉手链接",
    "脚轮链接", "锁链接",
    "警告", "决策",
]


def _write_csv(csv_mod, results, as_csv):
    with open(as_csv, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv_mod.writer(f)
        wr.writerow(CSV_HEADERS)
        for i, res in enumerate(results, 1):
            if res["ok"]:
                st = res["units"][0]["stats"] if res["units"] else {}
                b = st.get("bom", {})
                row = [i, res["w"], res["d"], res["h"], "OK",
                       st.get("label", ""), st.get("base", ""), st.get("shelves", ""),
                       len(res["parts"]), len(res["joints"]),
                       st.get("doors", ""), st.get("drawers", ""),
                       st.get("drawer_h", ""), st.get("mass_est_kg", ""),
                       b.get("profile_post"), b.get("profile_rail"),
                       b.get("slide"), b.get("hinge"),
                       b.get("handle_door"), b.get("handle_drawer"),
                       b.get("caster"), b.get("lock"),
                       b.get("profile_link"), b.get("profile_rail_link"),
                       b.get("slide_link"), b.get("hinge_link"),
                       b.get("handle_door_link"), b.get("handle_drawer_link"),
                       b.get("caster_link"), b.get("lock_link"),
                       " / ".join(res.get("warnings", [])),
                       " / ".join(res["decisions"])]
            else:
                row = ([i, res["w"], res["d"], res["h"], "FAIL"]
                       + [""] * (len(CSV_HEADERS) - 7)
                       + [" / ".join(res["errors"]), ""])
            wr.writerow(row)


def _print_bom(results):
    print("\n选型结果（每个规格按自己的行程/门宽/门重选件）")
    print("  " + "-" * 118)
    print(f"  {'#':<4}{'W':<6}{'D':<6}{'H':<6}{'滑轨':<15}{'合页':<14}"
          f"{'门拉手':<17}{'抽屉拉手':<17}{'立柱型材':<22}")
    print("  " + "-" * 118)
    for i, res in enumerate(results, 1):
        if not res.get("ok"):
            continue
        st = res["units"][0]["stats"] if res.get("units") else {}
        b = st.get("bom", {})
        print(f"  {i:<4}{res['w']:<6.2f}{res['d']:<6.2f}{res['h']:<6.2f}"
              f"{str(b.get('slide')):<15}{str(b.get('hinge')):<14}"
              f"{str(b.get('handle_door')):<17}{str(b.get('handle_drawer')):<17}"
              f"{str(b.get('profile_post')):<22}")
    print("  " + "-" * 118)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w", type=float)
    ap.add_argument("--d", type=float)
    ap.add_argument("--h", type=float)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", type=str, default=None)
    ap.add_argument("--csv", type=str, default=None)
    ap.add_argument("--bom", action="store_true")
    a = ap.parse_args()

    if a.all:
        res = run_all(a.json, a.csv)
        if a.bom:
            _print_bom(res)
    elif any(value is not None for value in (a.w, a.d, a.h)):
        if any(value is None for value in (a.w, a.d, a.h)):
            ap.error("生成单柜时请同时提供 --w、--d 和 --h")
        res = build_layout(a.w, a.d, a.h)
        print_one(res)
        if not res["ok"]:
            raise SystemExit(1)
        if a.json:
            with open(a.json, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
  
