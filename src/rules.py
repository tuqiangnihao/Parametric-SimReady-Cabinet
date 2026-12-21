# -*- coding: utf-8 -*-
"""
rules.py —— 柜体自动生成的「规则层」
====================================
这一层只放两类东西：
    1. 数据：尺寸上下限、系列档位、优先级、派生阈值
    2. 纯函数：判断"这个尺寸合不合理""该拆几个单元""几扇门""几个合页"

怎么填：
  - 每条规则用 R(值, 单位, 来源, 备注) 写成一行
  - source 写 "TBC" 的，表示「待你确认」——这些数我按行业常识给了个起点，
    但必须由你（有现场经验的人）拍板。改的时候只改第一个参数 value。
  - 全部改完，跑一次 python rules.py，看最后的「自检」有没有报错。
"""

VERSION = "0.2"

# ============================================================
# 0. 单位约定（全流程统一，别改）
# ============================================================
UNITS = {"length": "m", "mass": "kg", "angle": "deg"}

def R(value, unit, source, note=""):
    """一条规则 = 值 + 单位 + 来源 + 备注。填的时候只改 value。"""
    return {"value": value, "unit": unit, "source": source, "note": note}


# ============================================================
# 标准规格与单柜尺寸范围
# ============================================================
# 5×4×3 = 60 个单柜规格。每项输入须在该尺寸系列的最小值和最大值之间。
SERIES = {
    # 单柜宽
    "unit_width": [0.60, 0.80, 0.90, 1.00, 1.20],
    # 柜深
    "depth": [0.45, 0.50, 0.60, 0.70],
    # 柜高
    "height": [1.60, 1.80, 2.00],
}

# ============================================================
# 2. 极限值（上下限）—— 这一节最需要你填
# ============================================================
LIMITS = {
    # ---------- 柜体 ----------
    # 故意没有 cabinet_w_max：单柜最大宽 = max(SERIES["unit_width"])，由系列推导。
    # 之前单独写了 1.60，比系列最大档 1.20 还宽，于是 1.20~1.60 之间凭空多出一堆
    # "非标单柜"，总规格就不止 60 种了。别再把它加回来。

    # ---------- 门 ----------
    "door_w_min": R(0.30, "m", "行业常识", "再窄手伸不进去，合页也占位"),
    "door_w_max": R(0.60, "m", "行业常识",
                   "取 0.60 是为了覆盖最宽单元 1.20 的双开（内宽 1.12 → 每扇 0.56m）；"
                   "再宽门板下垂，合页扭矩吃不消"),
    "door_h_max": R(0.88, "m", "TBC",
                    "门高超这个就要 3 只合页（hinge_count 会用）。"
                    "取 0.88 让 1.80 深柜与 2.00 高柜分出档次；"
                    "同时决定门是否上下分节（ceil(门区/此值)）"),
    "door_mass_per_hinge": R(10.0, "kg", "已确认",
                              "单门超过这个重量要用 3 只合页（业主定 10kg）"),

    # ---------- 抽屉 ----------
    "drawer_h_min": R(0.15, "m", "TBC", "再矮放不进手和工具"),
    "drawer_h_max": R(0.25, "m", "TBC", "再高抽屉重心外移、下滑吃力"),
    "drawer_w_max": R(0.90, "m", "TBC", "超过要加中撑，否则面板下垂卡轨"),
    "drawer_load_max": R(30.0, "kg", "TBC", "超过换重载滑轨（IDB31 系列）"),

    # ---------- 结构 ----------
    "profile_span_max": R(1.20, "m", "TBC", "型材横梁无支撑跨度上限，超过要加中框"),
}

# ============================================================
# 3. 固定构造尺寸（型材/板厚/缝隙，一般不用改）
# ============================================================
DIM = {
    "post": R(0.040, "m", "AOB05-J4040GB", "4040 欧标型材截面边长"),
    "panel_t": R(0.003, "m", "TBC", "板件厚度，铝板 3mm / 冷板 1.5mm"),
    "gap_door": R(0.003, "m", "TBC", "门缝（单边）"),
    "gap_drawer": R(0.004, "m", "TBC", "抽屉面板缝"),
    "door_t": R(0.020, "m", "TBC", "门板总厚（外形尺寸，不是材料厚）"),
    "drawer_face_t": R(0.020, "m", "TBC", "抽屉面板厚度（外形尺寸）"),
    "sheet_t": R(0.0015, "m", "TBC", "门板/板件基材厚：1.5mm 冷板折弯"),
    "hollow_factor": R(1.30, "-", "TBC", "折弯边+加强筋+内衬的增重系数"),
}

# ============================================================
# 5. 纯函数：判断
# ============================================================
EPS = 1e-6


def snap(value, series):
    """取最近的配置档位，等距取较小档。"""
    return min(series, key=lambda s: (round(abs(s - value), 12), s))


def _range_error(label, value, lo, hi):
    if not lo <= value <= hi:
        return f"{label} {value}m 超出单柜范围 {lo:.2f}–{hi:.2f}m"
    return None


def w_min():
    """最小单元宽：从系列推导，不单独维护。"""
    return min(SERIES["unit_width"])


def w_max():
    """单柜最大宽：从系列推导，不单独维护。"""
    return max(SERIES["unit_width"])


def variants():
    """全部可选规格：5 宽 × 4 深 × 3 高 = 60 种。宽度是单元宽，不是总宽。"""
    return [{"unit_width": uw, "depth": d, "height": h}
            for uw in SERIES["unit_width"]
            for d in SERIES["depth"]
            for h in SERIES["height"]]


def steel_mass(w, h, t, density=7850.0):
    """实心钢板质量（kg）。只用于真的实心板件，别拿门的总厚来算门。"""
    return w * h * t * density


def panel_mass(w, h, sheet_t=None, factor=None, density=7850.0):
    """折弯钣金件质量（kg）：按基材厚算，再乘增重系数。

    这是选合页唯一正确的算法：门的"总厚 20mm"是外形，材料只有 1.5mm。
    拿 20mm 当实心钢板算，一扇门会算出 67kg，合页直接选错一档。
    """
    st = sheet_t if sheet_t is not None else DIM["sheet_t"]["value"]
    f = factor if factor is not None else DIM["hollow_factor"]["value"]
    return w * h * st * density * f


def plan_width(total_w):
    """校验单柜宽度并原样返回。"""
    error = _range_error("宽度", total_w, w_min(), w_max())
    if error:
        return {"strategy": "reject", "units": [], "total": 0.0, "delta": 0.0,
                "note": error}

    width_label = f"{total_w:.2f}" if total_w == round(total_w, 2) else str(total_w)
    return {"strategy": "single", "units": [total_w], "total": total_w,
            "delta": 0.0, "note": f"单柜 {width_label}m"}


def door_count(inner_w):
    """按扣除门缝后的净宽选单门或双门。"""
    dmax = LIMITS["door_w_max"]["value"]
    dmin = LIMITS["door_w_min"]["value"]
    gap = DIM["gap_door"]["value"]
    single = inner_w - 2 * gap
    double = (inner_w - 3 * gap) / 2
    if dmin - EPS <= single <= dmax + EPS:
        return {"count": 1, "each": single, "gap": gap, "ok": True,
                "note": "单扇够"}
    if dmin - EPS <= double <= dmax + EPS:
        return {"count": 2, "each": double, "gap": gap, "ok": True,
                "note": "双开，每扇在上下限内"}
    if single > dmax and double < dmin:
        # 切换到双门前，略放宽单门侧缝以保持门板宽度合规。
        gap = (inner_w - dmax) / 2
        return {"count": 1, "each": dmax, "gap": gap, "ok": True,
                "note": f"单门侧缝调至 {gap * 1000:.2f}mm"}
    return {"count": 2, "each": double, "gap": gap, "ok": False,
            "note": f"净宽 {inner_w:.3f}m 无法生成 {dmin}–{dmax}m 的柜门"}


def drawer_rows(zone_h, std_h=0.20):
    """抽屉分格：优先标准高，再按上下限修正。"""
    hmin = LIMITS["drawer_h_min"]["value"]
    hmax = LIMITS["drawer_h_max"]["value"]
    if zone_h < hmin - EPS:
        return {"count": 0, "height": 0.0, "ok": False,
                "note": f"抽屉区只有 {zone_h:.3f}m，低于最小抽屉高"}
    n = max(1, int(round(zone_h / std_h)))
    while n > 1 and zone_h / n < hmin - EPS:
        n -= 1
    while zone_h / n > hmax + EPS:
        n += 1
    h = zone_h / n
    return {"count": n, "height": round(h, 4),
            "ok": hmin - EPS <= h <= hmax + EPS,
            "note": f"{zone_h:.3f}m 分 {n} 格，每格 {h:.3f}m"}


def door_height(cabinet_h):
    """柜高 → 门高：减掉上下两道 4040 型材，再减双侧门缝。"""
    return cabinet_h - 2 * DIM["post"]["value"] - 2 * DIM["gap_door"]["value"]


def hinge_count(door_mass, door_h):
    """门重或门高任一超限 → 3 只合页。

    两个都要传：只看门重会漏掉"不重但很高"的门（高门下垂是刚度问题，不是重量问题）。
    """
    lim = LIMITS["door_mass_per_hinge"]["value"]
    hmax = LIMITS["door_h_max"]["value"]
    over = []
    if door_mass > lim + EPS:
        over.append(f"门重 {door_mass:.1f}kg > {lim}kg")
    if door_h > hmax + EPS:
        over.append(f"门高 {door_h:.2f}m > {hmax}m")
    return {"count": 3 if over else 2,
            "door_mass": round(door_mass, 2),
            "door_h": round(door_h, 4),
            "note": ("、".join(over) + " → 3 只合页") if over
                    else f"门重 {door_mass:.1f}kg ≤ {lim}kg 且门高 {door_h:.2f}m ≤ {hmax}m → 2 只合页"}


def check_request(w, d, h):
    """校验单柜范围，保留输入的外形尺寸。"""
    pw = plan_width(w)
    depths, heights = SERIES["depth"], SERIES["height"]
    errors = [error for error in (
        pw["note"] if pw["strategy"] == "reject" else None,
        _range_error("深度", d, min(depths), max(depths)),
        _range_error("高度", h, min(heights), max(heights)),
    ) if error]
    if errors:
        return {"ok": False, "errors": errors, "decisions": [],
                "width": pw, "depth": d, "height": h}

    return {"ok": True, "errors": [], "decisions": [f"宽度：{pw['note']}"],
            "width": pw, "depth": d, "height": h}


# ============================================================
# 配置分档
# ============================================================
CONFIG_RULES = {
    1.60: {"mode": "all_drawer", "shelves": 0, "drawer_pattern": "one_big", "label": "全抽屉工具柜"},
    1.80: {"mode": "door_top", "shelves": 2, "drawer_pattern": "equal", "label": "门上抽屉下储物柜"},
    2.00: {"mode": "all_door", "shelves": 3, "drawer_pattern": "equal", "label": "全门高柜"},
}
BASE_RULES = {"shallow": "caster", "deep": "cup"}


def profile(w, h, d):
    """高度选柜型，深度选底脚。"""
    cfg = dict(CONFIG_RULES[snap(h, CONFIG_RULES)])
    depth = snap(d, SERIES["depth"])
    cfg["base"] = BASE_RULES["shallow" if depth <= 0.50 else "deep"]
    cfg["base_label"] = "万向轮" if cfg["base"] == "caster" else "脚杯"
    return cfg


# ============================================================
# 7. 自检 + 打印（python rules.py 直接跑这一节）
# ============================================================
def _fmt_table(title, data):
    print(f"\n{title}")
    print("-" * 78)
    for k, r in data.items():
        flag = "  ← 待确认" if r["source"] == "TBC" else ""
        print(f"  {k:<22} {r['value']:>8} {r['unit']:<4} {r['source']:<14}{flag}")
        if r["note"]:
            print(f"  {'':<22} {r['note']}")


def _self_check():
    print("=" * 78)
    print(f"rules.py  v{VERSION}   单位：{UNITS}")
    print("=" * 78)

    print("\n尺寸系列")
    print("-" * 78)
    for k, v in SERIES.items():
        print(f"  {k:<22} {v}")
    nw, nd, nh = len(SERIES["unit_width"]), len(SERIES["depth"]), len(SERIES["height"])
    print(f"  {'可选规格':<22} {nw} × {nd} × {nh} = {len(variants())} 种"
          "（范围内也可输入自定义尺寸）")

    _fmt_table("上限 / 下限（LIMITS）", LIMITS)
    _fmt_table("固定构造尺寸（DIM）", DIM)

    tbc = [k for k, r in list(LIMITS.items()) + list(DIM.items()) if r["source"] == "TBC"]
    print(f"\n还需你确认的项：{len(tbc)} 个")
    for k in tbc:
        print(f"  · {k}")

    # ---------- 自检 ----------
    print("\n" + "=" * 78)
    print("自检（保留输入尺寸，超出范围时报错）")
    print("=" * 78)
    for w, d, h in [(1.00, 0.60, 1.80), (0.910, 0.62, 1.75),
                    (1.45, 0.55, 1.85), (0.90, 0.71, 2.01)]:
        r = check_request(w, d, h)
        print(f"\n  输入 {w} × {d} × {h}   →   {'通过' if r['ok'] else '不通过'}")
        for x in r["decisions"]:
            print(f"    · {x}")
        for x in r["errors"]:
            print(f"    ✗ {x}")
        if r["ok"]:
            print(f"    → 成品 {r['width']['total']:.2f} × {r['depth']:.2f} × "
                  f"{r['height']:.2f} m")

    dr = drawer_rows(0.70)
    print(f"\n  抽屉示例：{dr['note']}")

    print(f"\n  门方案与合页（行 = 单元宽，列 = 柜高；门重按 1.5mm 折弯板，"
          f"阈值 门重 {LIMITS['door_mass_per_hinge']['value']}kg / "
          f"门高 {LIMITS['door_h_max']['value']}m）")
    print(f"    {'单元':<26}" + "".join(f"{h:.2f}m 柜".rjust(16) for h in SERIES["height"]))
    for uw in SERIES["unit_width"]:
        inner_u = uw - 2 * DIM["post"]["value"]
        dcu = door_count(inner_u)
        label = (f"{uw:.2f}m 内宽 {inner_u:.2f}m {dcu['count']}扇×{dcu['each']:.3f}m"
                 f"{'' if dcu['ok'] else ' ✗'}")
        cells = []
        for h in SERIES["height"]:
            dh = door_height(h)
            m = panel_mass(dcu["each"], dh)
            cells.append(f"{m:4.1f}kg→{hinge_count(m, dh)['count']}只".rjust(16))
        print(f"    {label:<26}" + "".join(cells))

    bad = []
    if LIMITS["door_w_min"]["value"] >= LIMITS["door_w_max"]["value"]:
        bad.append("门宽下限 ≥ 上限")
    if LIMITS["drawer_h_min"]["value"] >= LIMITS["drawer_h_max"]["value"]:
        bad.append("抽屉高下限 ≥ 上限")
    if "cabinet_w_max" in LIMITS:
        bad.append("又出现了 cabinet_w_max：单柜宽上限只能由系列推导")
    if len(variants()) != nw * nd * nh:
        bad.append("可选规格数与系列档位数不符")

    # 每个系列单元宽都必须能做出合规的门（否则这条档位是废的）
    for uw in SERIES["unit_width"]:
        dcu = door_count(uw - 2 * DIM["post"]["value"])
        if not dcu["ok"]:
            bad.append(f"{uw}m 单元做不出合规门：{dcu['note']}")

    for v in variants():
        spec = (v["unit_width"], v["depth"], v["height"])
        result = check_request(*spec)
        if not result["ok"] or (result["width"]["total"], result["depth"], result["height"]) != spec:
            bad.append(f"标准规格 {spec} 未原样通过校验")
    for spec in ((0.5999, 0.60, 1.80), (1.2001, 0.60, 1.80),
                 (0.90, 0.4499, 1.80), (0.90, 0.7001, 1.80),
                 (0.90, 0.60, 1.5999), (0.90, 0.60, 2.0001)):
        if check_request(*spec)["ok"]:
            bad.append(f"超限规格 {spec} 通过了校验")

    # 合页规则必须同时看门重和门高（两个方向都要能触发 3 只）
    if hinge_count(1.0, 0.60)["count"] != 2:
        bad.append("轻门矮门应 2 只合页")
    if hinge_count(1.0, LIMITS["door_h_max"]["value"] + 0.10)["count"] != 3:
        bad.append("门高超限应 3 只合页")
    if hinge_count(LIMITS["door_mass_per_hinge"]["value"] + 1.0, 0.60)["count"] != 3:
        bad.append("门重超限应 3 只合页")

    print("\n" + ("规则自洽 ✓" if not bad else "规则冲突 ✗ " + "；".join(bad)))


if __name__ == "__main__":
    _self_check()
