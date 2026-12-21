# -*- coding: utf-8 -*-


def _link(series, model):
    """单体型号页链接（某个具体型号的图纸/3D 下载页）。

    模式来自官方 3D 图库记录里的 WEB 字段：
        https://www.yhdfa.com/products/XAS31?productModel=XAS31
    按同样格式套到其他系列。
    """
    return f"https://www.yhdfa.com/products/{series}?productModel={model}"



FAMILY = {
    "AOB05": {
        "name": "欧标 40 型材·槽 8.2（J4040GB 立柱 / J4040T 横梁）",
        "range": ("立柱用 J4040GB 方型材；横梁 J4040T 的开孔面朝内。"
                  "边长 40；长度按 10mm 取整下单（厂家最小 0.5mm）"),
        "url": ("https://yiheda-embedded.partcommunity.com/3d-cad-models/"
                "?info=yiheda%2Fyhd_profile%2Feconomical%2Feuropean_standard%2F40_aob05.prj"),
        "ev": "[官方3D图库]",
    },
    "HFH31": {
        "name": "拆卸式铰链·加厚型·内装门·拔插型",
        "range": "规格 64；负载 10kg/只；上下偏置；ZDC 电泳黑",
        "url": ("https://solidmodels-embedded.customer-domain.partsolutions.com/"
                "3d-cad-models/?info=yiheda%2Fyhd_industrial%2Fj2%2Fhfh31_36_asmtab.prj"),
        "ev": "[官方3D图库]",
    },
    "IDA77": {
        "name": "工业滑轨·三节式·全长伸展（宽27·SPCC·环保镀锌蓝白）",
        "range": ("长度 200~500；行程 228.8~524.0（行程>轨长）；"
                  "承重 35→23kgf 随长度递减；A/B 为安装孔位"),
        "url": "",          # 选型表页面待补，不编造
        "ev": "[官方图纸] 用户提供选型表",
    },
    "CLU30": {
        "name": "脚踏式水平调节脚轮·平底活动型",
        "range": "轮径 64；容许载荷 200~260kg；尼龙轮",
        "url": ("https://solidmodels-embedded.customer-domain.partsolutions.com/"
                "3d-cad-models/?info=yiheda%2Fyhd_industrial%2Fj3%2Fclu30.prj"),
        "ev": "[官方3D图库]",
    },
    "XAH71": {
        "name": "管形拉手·内装型·圆管斜拉型",
        "range": "L=192/350/500/800（L1=226/384/534/834）；H=80.5；承重 50kg",
        "url": ("https://yiheda-embedded.partcommunity.com/3d-cad-models/"
                "xah71-79-%E7%AE%A1%E5%BD%A2%E6%8B%89%E6%89%8B-%E5%86%85%E8%A3%85%E5%9E%8B-"
                "%E5%9C%86%E7%AE%A1%E6%96%9C%E6%8B%89%E5%9E%8B-%E6%80%A1%E5%90%88%E8%BE%BE"
                "3d%E7%94%B5%E5%AD%90%E5%9B%BE%E5%BA%93"
                "?info=yiheda%2Fyhd_industrial%2Fj2%2Fxah71_79.prj"),
        "ev": "[官方图纸] 用户提供选型表 + 官方3D图库",
    },
    "XAN62": {
        "name": "防滑型圆形拉手（XAN61_62 系列）·外螺纹安装型",
        "range": "XAN61 L=160（L1=192,L2=108）；XAN62 L=260（L1=292,L2=200）",
        "url": ("https://solidmodels-embedded.customer-domain.partsolutions.com/"
                "3d-cad-models/?info=yiheda%2Fyhd_industrial%2Fj2%2Fxan61_62.prj"),
        "ev": "[官方图纸] 用户提供选型表",
    },
    "XAS31": {
        "name": "圆柱锁（XAS31_32 系列）",
        "range": "止口高度 51.5；20 系列；无锁芯/带锁芯",
        "url": ("https://solidmodels-embedded.customer-domain.partsolutions.com/"
                "3d-cad-models/?info=yiheda%2Fyhd_industrial%2Fj2%2Fxas31_32.prj"),
        "ev": "[官方3D图库]",
    },
    # 脚杯：WAD72/WAD74 带胶垫，WAD77/WAD78 无胶垫
    "WAD72": {
        "name": "调节脚杯（带胶垫 · WAD72/74）",
        "range": "D=60/80/100；M=16/20/24；L=100/125/150/200；H=21.5/36.5/40.5；承载 700~950kg",
        "url": "",
        "ev": "[官方图纸] 用户提供选型表",
    },
}


def family_of(code):
    """从件号反查系列：'IDA77-500' → 'IDA77'；'HFH31-64×2' → 'HFH31'。"""
    if not code:
        return None
    base = code.split("×")[0].strip()
    return base.split("-")[0].strip()

# ============================================================
# 型材：两种截面，按用途分
#   AOB05-J4040GB —— 方型材，用在 4 根角柱（立柱）
#   AOB05-J4040T —— 单面开孔型材，用在所有横梁（Rail）
# 40×40，槽 8.2；GB 型每米重待核实，T 型暂估 1.18kg/m。
#
# ★ 截面局部坐标约定（建模/导出 STEP 时必须按这个摆，否则装配会转错角）
#   局部 +Z = 长度方向（挤出方向）
#   局部 +X / +Y = 截面内两轴；从 +Z 方向往回看，+X 向右、+Y 向上
#   AOB05-J4040T：开孔面就是 +X 面；+Y / −X / −Y 三面为平面或普通槽
#                 → 装配时「+X 面」指向柜体内侧
# ============================================================
PROFILE_SERIES = {
    "AOB05-J4040GB": {"section": 0.040, "kg_per_m": None, "max_span": 1.30,
                      "use": "post", "feature": "方截面",
                      "evidence": "[官方3D图库] AOB05 系列 J4040GB 规格"},
    "AOB05-J4040T": {"section": 0.040, "kg_per_m": 1.18, "max_span": 1.30,
                     "use": "rail", "feature": "开孔面", "feature_dir": "+X",
                     "evidence": "[官方截面] J4040T 单面开孔；每米重待核实"},
}


def pick_profile(length_m, span_m, kind="post"):
    """按用途选截面：post → J4040GB，rail → J4040T；再按长度下料。"""
    for series, p in PROFILE_SERIES.items():
        if p.get("use") != kind:
            continue
        if span_m <= p["max_span"] + 1e-9:
            l_mm = int(round(length_m * 1000 / 10.0)) * 10
            code = f"{series}-L{l_mm}"
            return {"code": code, "series": series, "len_mm": l_mm,
                    "kg_per_m": p["kg_per_m"], "use": kind,
                    "feature": p["feature"], "evidence": p["evidence"],
                    "link": _link("AOB05", code)}
    return None


# ============================================================
# 合页：按门重选（只有一个档，超载返回 None 让上层报错）
# ============================================================
HINGES = [
    {"code": "HFH31-64", "load_kg": 10.0, "hole_pitch": 0.032, "open_deg": 110,
     "evidence": "[官方] 内装门 拔插型 上下偏置 负载10kg"},
]


def pick_hinge(door_mass):
    for h in HINGES:
        if door_mass <= h["load_kg"] + 1e-9:
            out = dict(h)
            out["link"] = _link("HFH31", h["code"])
            return out
    return None


# ============================================================
# 滑轨：IDA77（三节式·全长伸展·宽27·SPCC·环保镀锌蓝白）
# 数据来自怡合达 IDA77 选型表（用户提供的图纸）：
#   型号 | 滑轨长度 | 滑轨行程 | A    | B    | 承重(1副) | 重量
#   200  | 200      | 228.8    | 140  | 160  | 35kgf     | 0.58
#   250  | 250      | 276.2    | 190  | 210  | 32kgf     | 0.74
#   300  | 300      | 327.2    | 240  | 260  | 30kgf     | 0.90
#   350  | 350      | 376.4    | 290  | 310  | 28kgf     | 1.06
#   400  | 400      | 425.6    | 340  | 360  | 26kgf     | 1.22
#   450  | 450      | 474.8    | 390  | 410  | 25kgf     | 1.38
#   500  | 500      | 524.0    | 440  | 460  | 23kgf     | 1.54
# ★ 行程 > 轨长（全展三节），所以"行程=0.9×轨长"的旧假设是错的
# ★ 承重随长度递减，选长轨必须校验承重
# ============================================================
SLIDE_SERIES = "IDA77"

SLIDES = [
    {"code": "IDA77-200", "length": 0.200, "travel": 0.2288, "A": 0.140, "B": 0.160,
     "load_kg": 35, "mass": 0.58},
    {"code": "IDA77-250", "length": 0.250, "travel": 0.2762, "A": 0.190, "B": 0.210,
     "load_kg": 32, "mass": 0.74},
    {"code": "IDA77-300", "length": 0.300, "travel": 0.3272, "A": 0.240, "B": 0.260,
     "load_kg": 30, "mass": 0.90},
    {"code": "IDA77-350", "length": 0.350, "travel": 0.3764, "A": 0.290, "B": 0.310,
     "load_kg": 28, "mass": 1.06},
    {"code": "IDA77-400", "length": 0.400, "travel": 0.4256, "A": 0.340, "B": 0.360,
     "load_kg": 26, "mass": 1.22},
    {"code": "IDA77-450", "length": 0.450, "travel": 0.4748, "A": 0.390, "B": 0.410,
     "load_kg": 25, "mass": 1.38},
    {"code": "IDA77-500", "length": 0.500, "travel": 0.5240, "A": 0.440, "B": 0.460,
     "load_kg": 23, "mass": 1.54},
]


def pick_slide(travel_need, depth_avail, load_kg=None):
    """够用且最长的：装得下、行程够（可选校验承重）。

    load_kg=None 表示不校核承重 —— 用于仿真场景：抽屉是空的，
    只关心抽屉自重与拉出限位，不关心能装多少货。
    若传了 load_kg，则承重也要满足（承重随长度递减，长轨可能反而不合格）。
    """
    cand = [s for s in SLIDES
            if s["length"] <= depth_avail + 1e-9
            and s["travel"] >= travel_need - 1e-9]
    if load_kg is not None:
        cand = [s for s in cand if s["load_kg"] >= load_kg - 1e-9]
    if not cand:
        return None
    best = max(cand, key=lambda s: s["length"])
    out = dict(best)
    out["link"] = _link(SLIDE_SERIES, best["code"])
    out["evidence"] = "[官方图纸] IDA77 选型表"
    return out


# ============================================================
# 脚轮（CLU30 平底活动型·脚轮调节型·支架 Q235A 镀锌·轮 NE 尼龙黑 双滚珠）
# 数据来自 CLU30 选型表（用户提供）：
#   D  | H   | H1  | h   | F  | A  | B   | C  | E  | E1 | d | R   | 允许载荷 | 重量
#   64 | 96  | 108 | 102 | 45 | 85 | 105 | 60 | 80 | 77 | 9 | 136 | 200kg   | 1.79
#   75 | 114 | 126 | 120 | 45 | 85 | 105 | 60 | 80 | 77 | 9 | 150 | 260kg   | 1.89
# ★ H 是安装高（96/114），会直接改变柜内净高，必须用真值
# ============================================================
CASTERS = [
    {"code": "CLU30-D64-NE", "D": 64, "H": 0.096, "H1": 0.108, "h": 0.102,
     "F": 0.045, "A": 0.085, "B": 0.105, "C": 0.060, "E": 0.080, "E1": 0.077,
     "d": 0.009, "R": 0.136, "load_kg": 200, "mass": 1.79,
     "evidence": "[官方图纸] CLU30 选型表"},
    {"code": "CLU30-D75-NE", "D": 75, "H": 0.114, "H1": 0.126, "h": 0.120,
     "F": 0.045, "A": 0.085, "B": 0.105, "C": 0.060, "E": 0.080, "E1": 0.077,
     "d": 0.009, "R": 0.150, "load_kg": 260, "mass": 1.89,
     "evidence": "[官方图纸] CLU30 选型表"},
]


def pick_caster(cab_w, total_mass=None):
    """按柜宽选轮径：≥1.00 → D75（宽柜更重、越障/推动阻力更大）。

    两只的允许载荷 200/260kg 都远大于实际单只负载（<60kg），
    所以用柜宽而不是承重来分档；承重只做校验。
    """
    want = 75 if cab_w >= 1.00 - 1e-9 else 64
    for c in CASTERS:
        if c["D"] == want:
            out = dict(c)
            out["link"] = _link("CLU30", c["code"])
            if total_mass is not None and total_mass / 4.0 * 1.5 > c["load_kg"]:
                out["warn"] = f"单只负载 {total_mass/4*1.5:.0f}kg 超过 {c['load_kg']}kg"
            return out
    return None


# ============================================================
# 拉手（数据来自怡合达选型表，用户提供的图纸）
# XAH71 管形拉手·内装型·圆管斜拉型
#   L(握管长) | L1(总长) | H(高) | 承重 | 重量
#   192 | 226 | 80.5 | 50kg | 0.38
#   350 | 384 | 80.5 | 50kg | 0.72
#   500 | 534 | 80.5 | 50kg | 1.05
#   800 | 834 | 80.5 | 50kg | 1.70
# 只有这 4 个 L，没有 160/200/240/300/400
# ------------------------------------------------------------
# XAN61 / XAN62 防滑型圆形拉手
#   代码  | L   | L1  | L2  | 重量
#   XAN61 | 160 | 192 | 108 | 0.33
#   XAN62 | 260 | 292 | 200 | 0.45
# 只有这两档
# ============================================================
DOOR_HANDLES = [
    {"L": 0.192, "L1": 0.226, "H": 0.0805, "load_kg": 50, "mass": 0.38},
    {"L": 0.350, "L1": 0.384, "H": 0.0805, "load_kg": 50, "mass": 0.72},
    {"L": 0.500, "L1": 0.534, "H": 0.0805, "load_kg": 50, "mass": 1.05},
    {"L": 0.800, "L1": 0.834, "H": 0.0805, "load_kg": 50, "mass": 1.70},
]
DRAWER_HANDLES = [
    {"code": "XAN61", "L": 0.160, "L1": 0.192, "L2": 0.108, "mass": 0.33},
    {"code": "XAN62", "L": 0.260, "L1": 0.292, "L2": 0.200, "mass": 0.45},
]


def pick_handle(target_len, max_len=None, kind="door"):
    """按目标长度就近取档（只用选型表里真实存在的规格）。"""
    if kind == "door":
        pool = [h for h in DOOR_HANDLES if max_len is None or h["L"] <= max_len + 1e-9]
        if not pool:
            return None
        best = min(pool, key=lambda h: (abs(h["L"] - target_len), -h["L"]))
        code = f"XAH71-{int(round(best['L'] * 1000))}"
        return {"code": code, "series": "XAH71", "len": best["L"], "L1": best["L1"],
                "H": best["H"], "mass": best["mass"], "target": round(target_len, 3),
                "evidence": "[官方图纸] XAH71 选型表", "link": _link("XAH71", code)}

    pool = [h for h in DRAWER_HANDLES if max_len is None or h["L"] <= max_len + 1e-9]
    if not pool:
        return None
    best = min(pool, key=lambda h: (abs(h["L"] - target_len), -h["L"]))
    return {"code": best["code"], "series": best["code"], "len": best["L"],
            "L1": best["L1"], "L2": best["L2"], "mass": best["mass"],
            "target": round(target_len, 3),
            "evidence": "[官方图纸] XAN61/62 选型表",
            "link": _link(best["code"], best["code"])}


# ============================================================
# 脚杯（调节脚）—— 数据来自 WAD 系列选型表（用户提供）
#   代码 WAD72/WAD74 带胶垫，WAD77/WAD78 无胶垫
#   D(底盘) | M(螺纹) | L(螺杆长) | H(底座高) | S(对边) | V | 承载 | 重量
#    60 | 16 | 100 | 21.5 | 24 | 10 | 700 | 0.44
#    60 | 20 | 100 | 21.5 | 30 | 13 | 750 | 0.74
#    80 | 16 | 100 | 36.5 | 24 | 10 | 800 | 0.90
#    80 | 20 | 100 | 36.5 | 30 | 13 | 850 | 1.00
#   100 | 16 | 100 | 40.5 | 24 | 10 | 800 | 1.26
#   100 | 20 | 100 | 40.5 | 30 | 13 | 900 | 1.34
#   100 | 24 | 100 | 40.5 | 36 | 16 | 950 | 1.40
# 带胶垫的 WAD72 取 T=3.5mm，柜体安装面高度取 T + H + V + L/2。
# 选型：按柜宽定底盘直径（柜越大越稳），承载远够用（700kg vs 单只 <60kg）
# ============================================================
FOOT_SIZES = [
    {"D": 60, "M": 16, "L": 0.100, "H": 0.0215, "S": 0.024, "V": 0.010,
     "load_kg": 700, "mass": 0.44},
    {"D": 80, "M": 16, "L": 0.100, "H": 0.0365, "S": 0.024, "V": 0.010,
     "load_kg": 800, "mass": 0.90},
    {"D": 100, "M": 20, "L": 0.100, "H": 0.0405, "S": 0.030, "V": 0.013,
     "load_kg": 900, "mass": 1.34},
]


def pick_foot(cab_w, load_kg=None):
    """按柜宽选底盘直径：≤0.80 → D60；≤1.00 → D80；其余 D100。"""
    want = 60 if cab_w <= 0.80 + 1e-9 else (80 if cab_w <= 1.00 + 1e-9 else 100)
    for f in FOOT_SIZES:
        if f["D"] == want:
            out = dict(f)
            length_mm = round(f["L"] * 1000)
            out["code"] = f"WAD72-D{f['D']}-M{f['M']}-L{length_mm}"
            out["T"] = 0.0035
            out["install_h"] = round(out["T"] + f["H"] + f["V"] + f["L"] / 2, 6)
            out["evidence"] = "[官方图纸] WAD 系列选型表（带胶垫）"
            out["link"] = _link("WAD72", out["code"])
            return out
    return None


# ============================================================
# 锁：按「钣金厚度」选（不是门总厚！锁装在 1.5mm 蒙皮上）
# ============================================================
LOCKS = [
    {"code": "XAS31", "bore_h": 0.0515, "t_min": 0.001, "t_max": 0.004,
     "evidence": "[官方] 圆柱锁20系列 止口51.5"},
]


def pick_lock(sheet_t):
    for l in LOCKS:
        if l["t_min"] <= sheet_t <= l["t_max"]:
            out = dict(l)
            out["link"] = _link("XAS31", l["code"])
            return out
    return None
