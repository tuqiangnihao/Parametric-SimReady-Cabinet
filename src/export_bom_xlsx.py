# -*- coding: utf-8 -*-
"""
export_bom_xlsx.py —— 把 60 个规格的选型结果导成 Excel（型号单元格自带怡合达页面超链接）
使用安装了 openpyxl 的 Python 运行：
  python export_bom_xlsx.py
"""
import os
import sys

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import layout  # noqa: E402
import catalog  # noqa: E402

OUT = os.path.join(HERE, "layout_out", "选型BOM.xlsx")

# (列名, 宽度, 取哪个字段)
COLS = [
    ("序号", 6, "idx"),
    ("宽m", 7, "w"),
    ("深m", 7, "d"),
    ("高m", 7, "h"),
    ("柜型", 20, "label"),
    ("底部件型号", 19, ("base", "base_link")),
    ("层板", 6, "shelves"),
    ("零件数", 7, "parts"),
    ("关节数", 7, "joints"),
    ("门扇", 6, "doors"),
    ("抽屉格", 7, "drawers"),
    ("抽屉高m", 9, "drawer_h"),
    ("质量kg(估)", 10, "mass"),
    ("立柱型材", 24, ("profile_post", "profile_link")),
    ("横梁型材", 24, ("profile_rail", "profile_rail_link")),
    ("滑轨", 15, ("slide", "slide_link")),
    ("合页", 15, ("hinge", "hinge_link")),
    ("门拉手", 16, ("handle_door", "handle_door_link")),
    ("抽屉拉手", 16, ("handle_drawer", "handle_drawer_link")),
    ("锁", 12, ("lock", "lock_link")),
    ("警告", 40, "warnings"),
    ("决策日志", 70, "decisions"),
]

HEAD_FILL = PatternFill("solid", fgColor="1F3864")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=10)
LINK_FONT = Font(color="0563C1", underline="single", size=10)
BODY_FONT = Font(size=10)
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def main():
    results = [layout.build_layout(v["unit_width"], v["depth"], v["height"])
               for v in layout.rules.variants()]

    wb = Workbook()
    ws = wb.active
    ws.title = "选型BOM"

    # 表头
    for c, (name, width, _) in enumerate(COLS, 1):
        cell = ws.cell(row=1, column=c, value=name)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.row_dimensions[1].height = 30

    for r, res in enumerate(results, 1):
        if not res["ok"]:
            continue
        st = res["units"][0]["stats"] if res["units"] else {}
        b = st.get("bom", {})
        vals = {
            "idx": r, "w": res["w"], "d": res["d"], "h": res["h"],
            "label": st.get("label", ""),
            "shelves": st.get("shelves", ""),
            "parts": len(res["parts"]), "joints": len(res["joints"]),
            "doors": st.get("doors"), "drawers": st.get("drawers"),
            "drawer_h": st.get("drawer_h"), "mass": st.get("mass_est_kg"),
            "warnings": " / ".join(res.get("warnings", [])),
            "decisions": " / ".join(res["decisions"]),
        }
        row = r + 1
        for c, (_, _, key) in enumerate(COLS, 1):
            if isinstance(key, tuple):
                code_key, link_key = key
                value = b.get(code_key) or ""
                cell = ws.cell(row=row, column=c, value=value)
                # 主表链接指向「系列选型表」——用来核对该档是否合理、还有哪些档
                fam = catalog.FAMILY.get(catalog.family_of(value))
                link = ((fam or {}).get("url") or b.get(link_key))
                if link and value:
                    cell.hyperlink = link
                    cell.font = LINK_FONT
                else:
                    cell.font = BODY_FONT
            else:
                cell = ws.cell(row=row, column=c, value=vals.get(key))
                cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center",
                                       wrap_text=(key in ("warnings", "decisions")))
        # 行高：有警告的行略高
        if res.get("warnings"):
            ws.row_dimensions[row].height = 30

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLS))}{ws.max_row}"

    # 说明页
    ws2 = wb.create_sheet("说明")
    notes = [
        ["生成方式", "layout.py 遍历 rules.variants() 的 60 个规格，catalog.py 按需求选型；本表由脚本自动生成，手改无效"],
        ["型号单元格链接", "指向该系列的【选型表】（怡合达 3D 图库「明细表」页）：列出该系列所有规格、孔距、承重，用来核对「为什么选这一档」、还有哪些档没选"],
        ["单体型号页", "格式 www.yhdfa.com/products/<系列号>?productModel=<件号>（点开下载该型号图纸/3D）。本表未放这一列，需要时按格式拼即可"],
        ["证据等级", "[官方3D图库] = 件号/参数/选型表页面来自怡合达 3D 图库；[推导] = 系列确定、规格按档位推的，采购前需核实"],
        ["柜型规则（硬分配，60 个总数不变）",
         "h=1.60 → 全抽屉工具柜（1 大 + 其余等高，宽柜加中撑分两列）；"
         "h=1.80 → 门上抽屉下 + 门内 2 层板；"
         "h=2.00 → 全门高柜 + 门内 3 层板 + 门上下分节"],
        ["底部规则", "柜深 450 或 500 mm 用脚轮，600 或 700 mm 用脚杯。两者型号均列在主表 F 列。"],
        ["拉手尺寸语义（易错）",
         "XAH71 门拉手：L=握管长，L1=总长（含两端），H=80.5 是【最外表面到门面】，管径 Ø32，2-M8 深15。"
         "握管中心 = 门面 −(H − Ø/2)。XAN61/62 抽屉拉手：U 形，总高 61 是【最外表面到抽屉面】，杆宽 28，2-M8。"],
        ["TBC 项", "rules.py 里标 TBC 的数值是暂定假设，需按实际产品校准"],
    ]
    ws2.column_dimensions["A"].width = 14
    ws2.column_dimensions["B"].width = 110
    for i, (k, v) in enumerate(notes, 1):
        ws2.cell(row=i, column=1, value=k).font = Font(bold=True, size=10)
        c = ws2.cell(row=i, column=2, value=v)
        c.font = Font(size=10)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws2.row_dimensions[i].height = 30

    # ---- Sheet 3：选型表索引（系列级，用来决定选哪一档） ----
    ws3 = wb.create_sheet("选型表索引")
    heads = ["系列号", "名称", "选型表里能选什么", "选型表链接（点开选型）", "证据"]
    widths = [10, 38, 58, 70, 14]
    for c, (h, w) in enumerate(zip(heads, widths), 1):
        cell = ws3.cell(row=1, column=c, value=h)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws3.column_dimensions[get_column_letter(c)].width = w
    ws3.row_dimensions[1].height = 30
    for r, (series, info) in enumerate(catalog.FAMILY.items(), 2):
        ws3.cell(row=r, column=1, value=series).font = Font(bold=True, size=10)
        ws3.cell(row=r, column=2, value=info["name"]).font = BODY_FONT
        ws3.cell(row=r, column=3, value=info["range"]).font = BODY_FONT
        c4 = ws3.cell(row=r, column=4)
        if info.get("url"):
            c4.value = "打开选型表 →"
            c4.hyperlink = info["url"]
            c4.font = LINK_FONT
        else:
            c4.value = "待补（未找到该系列选型表页面）"
            c4.font = Font(color="C00000", size=10, bold=True)
        ws3.cell(row=r, column=5, value=info["ev"]).font = BODY_FONT
        for c in range(1, 6):
            ws3.cell(row=r, column=c).alignment = Alignment(vertical="center", wrap_text=True)
            ws3.cell(row=r, column=c).border = BORDER
        ws3.row_dimensions[r].height = 34
    ws3.freeze_panes = "A2"

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    try:
        wb.save(OUT)
        print("SAVED", OUT)
    except PermissionError:
        alt = OUT.replace(".xlsx", "_new.xlsx")
        wb.save(alt)
        print("LOCKED, SAVED", alt)

    # 统计各类件的档位分布
    from collections import Counter
    for k in ("profile_post", "slide", "hinge", "handle_door", "handle_drawer"):
        c = Counter((r["units"][0]["stats"]["bom"].get(k) if r.get("units") else None)
                    for r in results if r["ok"])
        print(f"  {k:<14}", dict(c))


if __name__ == "__main__":
    main()
