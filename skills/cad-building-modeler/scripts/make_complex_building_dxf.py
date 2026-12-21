#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_complex_building_dxf.py — 生成 63 张“四层框架-剪力墙综合楼”复杂验证图纸（DXF，v2.8.0 土建配筋/混凝土专项）

目的：用比 23 张两层演示更复杂的图纸压测“分割 → 提取 → 建模 → GTJ/GQI 识别材料”全链路：
  - 6 个模型楼层：基础层、一层、二层、三层、四层、屋面层；
  - 5×4 轴网（A~E、1~4，共 20 个轴交点，18.0m×12.6m）；
  - 基础：筏板 FB、条形基础 TJ、独立基础 DJ、承台 CT、桩 ZH、基础梁 JCL；
  - 结构：框架柱 KZ、构造柱 GZ、暗柱 AZ；框架梁 KL、屋面框架梁 WKL、非框架梁 L、
    连梁 LL、圈梁 QL、过梁 GL、基础梁 JCL；现浇板 LB、悬挑板 XB、屋面板 WB；剪力墙 Q、砌体墙 MQ；
    门 M、窗 C、楼梯 LT；
  - 安装（GQI 全专业）：给水 JL、排水 WL、消防 XL、空调水 KT、空调风 KT-F、防排烟 PY、通风 TF、
    强电桥架/配管 AL、弱电 RD、火灾报警 FAS、设备（配电箱/弱电箱/水泵/空调机组/排烟风机/消防主机）、阀门 ZJF；
  - 63 张图：建筑 5、结构 16、安装 42（4 层×9 张 + 6 张系统图）。

标准标注语法与 cad_extract.py 一致（见 SKILL.md / references/model-schema.md）。
真实设计院图纸请不要直接套此语法，应按 adapters/prompt/model-extraction-prompt.md 生成 model_spec.json。

用法：
  python3 skills/cad-building-modeler/scripts/make_complex_building_dxf.py --out /tmp/complex_building.dxf
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

SCRIPT_DIR = Path(__file__).resolve().parent
SEG_SCRIPTS = SCRIPT_DIR.parent.parent / "cad-drawing-segmenter" / "scripts"
if str(SEG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SEG_SCRIPTS))
from make_demo_dxf import GAP, H, W, add_sheet  # noqa: E402

# 轴网：5 条纵向轴线（A~E）、4 条横向轴线（1~4），总尺寸 18.0m × 12.6m
GRID_X = {"A": 0.0, "B": 4.5, "C": 9.0, "D": 13.5, "E": 18.0}
GRID_Y = {"1": 0.0, "2": 4.2, "3": 8.4, "4": 12.6}
G = {f"{a}{n}": (x, y) for a, x in GRID_X.items() for n, y in GRID_Y.items()}

# 模型楼层：id、名称、标高、层高（墙高从墙标注读取；这里保持一致）
STOREYS: List[Tuple[str, str, float, float]] = [
    ("BASE", "基础层", -1.8, 1.8),
    ("F1", "一层", 0.0, 4.2),
    ("F2", "二层", 4.2, 3.6),
    ("F3", "三层", 7.8, 3.6),
    ("F4", "四层", 11.4, 3.6),
    ("RF", "屋面层", 15.0, 3.0),
]
STOREY_BY_ID = {s[0]: {"id": s[0], "name": s[1], "elev": s[2], "height": s[3]} for s in STOREYS}
LOCAL_ORIGIN = (8000.0, 10000.0)


def L(x: float, y: float, ox: float, oy: float) -> Tuple[float, float]:
    return (ox + LOCAL_ORIGIN[0] + x * 1000.0, oy + LOCAL_ORIGIN[1] + y * 1000.0)


def T(msp, text: str, x: float, y: float, ox: float, oy: float, layer: str,
      h: float = 250.0, align=TextEntityAlignment.MIDDLE_CENTER) -> None:
    t = msp.add_text(text, height=h, dxfattribs={"layer": layer})
    t.set_placement(L(x, y, ox, oy), align=align)


def draw_grid(msp, ox: float, oy: float) -> None:
    for a, x in GRID_X.items():
        msp.add_line(L(x, -1.0, ox, oy), L(x, 13.6, ox, oy), dxfattribs={"layer": "GTJ-轴网"})
    for n, y in GRID_Y.items():
        msp.add_line(L(-1.0, y, ox, oy), L(19.0, y, ox, oy), dxfattribs={"layer": "GTJ-轴网"})
    for label, (x, y) in G.items():
        T(msp, label, x, y, ox, oy, "GTJ-轴网", h=170)


def rect(msp, x, y, w, d, ox, oy, layer):
    p = L(x, y, ox, oy)
    pts = [p, (p[0] + w * 1000, p[1]), (p[0] + w * 1000, p[1] + d * 1000), (p[0], p[1] + d * 1000)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})


def rect_center(msp, x, y, w, d, ox, oy, layer):
    rect(msp, x - w / 2.0, y - d / 2.0, w, d, ox, oy, layer)


def line(x1, y1, x2, y2, ox, oy, layer, msp):
    msp.add_line(L(x1, y1, ox, oy), L(x2, y2, ox, oy), dxfattribs={"layer": layer})


# ---------------------------------------------------------------- 轴网边
def all_grid_edges() -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    xs = list(GRID_X.keys())
    ys = list(GRID_Y.keys())
    for n in ys:
        for a, b in zip(xs, xs[1:]):
            out.append((f"{a}{n}", f"{b}{n}"))
    for a in xs:
        for n1, n2 in zip(ys, ys[1:]):
            out.append((f"{a}{n1}", f"{a}{n2}"))
    return out


ALL_EDGES = all_grid_edges()  # 16 个 X 向 + 15 个 Y 向 = 31 条


# ---------------------------------------------------------------- 建筑平面
def wall_height(storey: str) -> float:
    return STOREY_BY_ID[storey]["height"]


def emit_arch(msp, storey: str, ox: float, oy: float) -> None:
    Hh = wall_height(storey)
    if storey == "RF":
        walls = [
            ("Q9 200 3.0 V:C10@200 H:C8@200 拉筋C6@600×600(梅花)", "A1", "A2"),
            ("MQ9 200 3.0", "A2", "B2"),
            ("MQ10 200 3.0", "B1", "B2"),
        ]
    else:
        qn = {"F1": "Q1", "F2": "Q2", "F3": "Q3", "F4": "Q4"}[storey]
        qn2 = {"F1": "Q5", "F2": "Q6", "F3": "Q7", "F4": "Q8"}[storey]
        tie_a = {"F1": "拉筋C6@600×600(梅花)", "F2": "拉筋C8@600×600(双向)", "F3": "拉筋C6@600×600(梅花)", "F4": "拉筋C8@600×600(双向)"}[storey]
        tie_b = {"F1": "拉筋C6@400", "F2": "拉筋C6@400×400(梅花)", "F3": "拉筋C6@400", "F4": "拉筋C6@400×400(双向)"}[storey]
        walls = [
            (f"{qn} 200 {Hh} V:C12@200 H:C10@200 {tie_a}", "A1", "A2"),
            (f"{qn2} 200 {Hh} V:C10@200 H:C8@200 {tie_b}", "E1", "E2"),
            (f"MQ1 200 {Hh}", "A3", "A4"),
            (f"MQ2 200 {Hh}", "B1", "B2"),
            (f"MQ3 200 {Hh}", "D3", "D4"),
            (f"MQ4 200 {Hh}", "C1", "D1"),
            (f"MQ5 200 {Hh}", "A4", "B4"),
            (f"MQ6 200 {Hh}", "D1", "D2"),
        ]
    for spec, a, b in walls:
        x1, y1 = G[a]; x2, y2 = G[b]
        line(x1, y1, x2, y2, ox, oy, "GTJ-墙", msp)
        T(msp, f"{spec} @{a}-{b}", (x1 + x2) / 2 + 0.15, (y1 + y2) / 2 + 0.30, ox, oy, "GTJ-墙", h=180)

    if storey == "RF":
        opens = [
            ("GTJ-门", "M1021 1000×2100 @A1-A2", 1.0, 2.0),
            ("GTJ-窗", "C1518 1500×1800 @B1-B2", 5.5, 1.0),
            ("GTJ-窗", "C1215 1200×1500 @A2-B2", 6.5, 5.0),
        ]
    else:
        opens = [
            ("GTJ-门", f"M1021 1000×2100 @{ 'A1-A2' if storey in ('F1', 'F3') else 'E1-E2' }", 3.0, -0.5),
            ("GTJ-门", "M1521 1500×2100 @B1-B2", 4.8, 2.0),
            ("GTJ-门", "M0921 900×2100 @C1-D1", 11.6, -0.5),
            ("GTJ-窗", "C1518 1500×1800 @D3-D4", 13.8, 10.6),
            ("GTJ-窗", "C1818 1800×1800 @A3-A4", 0.5, 10.6),
            ("GTJ-窗", "C1518 1500×1800 @B1-B2", 5.4, 2.1),
            ("GTJ-窗", "C1518 1500×1800 @D1-D2", 13.8, 2.1),
            ("GTJ-窗", "C1215 1200×1500 @A4-B4", 2.2, 12.2),
        ]
    for layer, spec, tx, ty in opens:
        T(msp, spec, tx, ty, ox, oy, layer, h=180)

    # 楼梯：F1~F4 在 B1 附近，屋面层在 C1
    sx, sy = G["B1"] if storey != "RF" else G["C1"]
    rect(msp, sx + 0.1, sy + 0.4, 2.4, 2.8, ox, oy, "GTJ-楼梯")
    idx = {"F1": 1, "F2": 2, "F3": 3, "F4": 4, "RF": 5}[storey]
    T(msp, f"LT{idx} 2400×2800 150 @{'B1' if storey != 'RF' else 'C1'}", sx + 1.3, sy + 1.8, ox, oy, "GTJ-楼梯", h=180)
    T(msp, f"{STOREY_BY_ID[storey]['name']} 建筑平面（复杂综合楼验证）", 9.0, 14.2, ox, oy, "GTJ-轴网", h=300)


# ---------------------------------------------------------------- 基础平面
def emit_foundation(msp, ox: float, oy: float) -> None:
    # 筏板 FB1：覆盖 A1~B2 区域附近（6000×5000×500）
    fb = G["A1"]
    rect_center(msp, fb[0] + 3.0, fb[1] + 2.5, 6.0, 5.0, ox, oy, "GTJ-基础")
    T(msp, "FB1 6000×5000×500 C12@150 @A1", 3.0, 3.0, ox, oy, "GTJ-基础", h=170)
    # 条形基础 TJ1
    tx, ty = G["C4"]
    rect_center(msp, tx, ty, 4.2, 1.0, ox, oy, "GTJ-基础")
    T(msp, "TJ1 4200×1000×600 C12@150 @C4", tx, ty + 0.8, ox, oy, "GTJ-基础", h=160)
    # 承台 + 桩
    for label, ct_spec, pile_spec, tx2, ty2 in [
        ("E4", "CT1 2400×2400×800 C14@150", "ZH1 D600 L12000", 0.0, 1.0),
        ("A4", "CT2 1800×1800×700 C12@150", "ZH2 D500 L10000", 0.0, 0.9),
    ]:
        gx, gy = G[label]
        rect_center(msp, gx, gy, 2.4 if label == "E4" else 1.8, 2.4 if label == "E4" else 1.8, ox, oy, "GTJ-基础")
        T(msp, f"{ct_spec} @{label}", gx, gy + ty2, ox, oy, "GTJ-基础", h=160)
        T(msp, f"{pile_spec} @{label}", gx, gy - ty2, ox, oy, "GTJ-基础", h=160)
    # 独立基础：跳过筏板覆盖的 A1/A2/B1/B2、TJ 的 C4、承台的 E4/A4
    skip = {"A1", "A2", "B1", "B2", "C4", "E4", "A4"}
    for label, (gx, gy) in G.items():
        if label in skip:
            continue
        interior = label in {"B2", "C2", "D2", "B3", "C3", "D3"}
        if interior:
            rect_center(msp, gx, gy, 2.4, 2.4, ox, oy, "GTJ-基础")
            T(msp, f"DJ02 2400×2400×700 C14@150 @{label}", gx, gy + 1.2, ox, oy, "GTJ-基础", h=155)
        else:
            rect_center(msp, gx, gy, 2.0, 2.0, ox, oy, "GTJ-基础")
            T(msp, f"DJ01 2000×2000×600 C12@150 @{label}", gx, gy + 1.0, ox, oy, "GTJ-基础", h=155)
    # 基础梁 6 条
    fbeams = [("A1", "B1"), ("C1", "D1"), ("D1", "E1"), ("A1", "A2"), ("C1", "C2"), ("E1", "E2")]
    for i, (a, b) in enumerate(fbeams, 1):
        x1, y1 = G[a]; x2, y2 = G[b]
        line(x1, y1, x2, y2, ox, oy, "GTJ-基础梁", msp)
        T(msp, f"JCL{i} 300×700 4C25;4C25 C8@100/200(2) @{a}-{b}",
          (x1 + x2) / 2, (y1 + y2) / 2 - 0.45, ox, oy, "GTJ-基础梁", h=150)
    T(msp, "基础平面布置图（筏板/条基/独基/承台/桩/基础梁）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=300)


# ---------------------------------------------------------------- 柱平法
def column_specs(storey: str) -> List[Tuple[str, str, str, float, float]]:
    """返回 [(grid_label, spec_text, category_hint, w_m, d_m)]；通过编号前缀区分 KZ/GZ/AZ。"""
    out: List[Tuple[str, str, str, float, float]] = []
    if storey == "RF":
        for label in ["A1", "A2", "B1", "B2"]:
            out.append((label, "KZ1 500×500 角筋4C22 B边2C20 H边2C20 箍筋C8@100/200(2)", "框架柱", 0.5, 0.5))
        return out
    for label in G.keys():
        if label == "E4":
            out.append((label, "GZ1 300×300 4C14 C6@100/200(2)", "构造柱", 0.3, 0.3))
        elif label == "A4":
            out.append((label, "AZ1 400×500 角筋4C20 B边2C18 H边2C18 箍筋C8@100(2) 拉筋C6@400", "暗柱", 0.4, 0.5))
        elif label == "B3":
            out.append((label, "YBZ1 400×500 角筋4C22 B边2C20 H边2C20 箍筋C8@100(2) 拉筋C6@600×600(梅花)", "暗柱", 0.4, 0.5))
        elif label == "D3":
            out.append((label, "GBZ1 400×400 角筋4C18 B边2C16 H边2C16 箍筋C8@100/200(2)", "暗柱", 0.4, 0.4))
        elif label == "C3":
            out.append((label, "DZ1 400×500 角筋4C20 B边2C18 H边2C18 箍筋C8@100(2) 拉筋C6@400", "端柱", 0.4, 0.5))
        elif label in {"B2", "C2", "D2"}:
            out.append((label, "KZ2 600×600 角筋4C25 B边2C22 H边2C22 箍筋C10@100/200(4×4) 节点区C12@100(4×4) 拉筋C6@400", "框架柱", 0.6, 0.6))
        else:
            out.append((label, "KZ1 500×500 角筋4C25 B边2C20 H边2C20 箍筋C8@100/200(2)", "框架柱", 0.5, 0.5))
    return out


def emit_civil_notes(msp, ox: float, oy: float) -> None:
    """v2.8：在“一层柱平法施工图”空白区写入结构设计总说明与楼层混凝土强度等级表（设计说明图层，不产构件）。"""
    notes = [
        ("结构设计总说明（v2.8 土建专项验证）", 360),
        ("1. 抗震等级：三级；混凝土采用预拌商品混凝土。", 270),
        ("2. 混凝土：基础垫层C20，基础C35(P8)，构造柱、圈梁、过梁C25，框架柱C40，墙柱C40，梁板C30，楼梯C25。", 240),
        ("3. 保护层厚度：基础40mm，柱20mm，梁板20mm，剪力墙20mm。", 270),
        ("4. 楼层混凝土强度等级表：", 270),
        ("楼层 墙柱 梁板 楼梯", 270),
        ("1~2层 C40 C30 C25", 270),
        ("3~4层 C35 C30 C25", 270),
        ("屋面层 C30 C30 C30", 270),
    ]
    for i, (txt, h) in enumerate(notes):
        t = msp.add_text(txt, height=h, dxfattribs={"layer": "设计说明"})
        t.set_placement((ox + 27600, oy + 33800 - i * 1750), align=TextEntityAlignment.MIDDLE_LEFT)


def emit_columns(msp, storey: str, ox: float, oy: float) -> None:
    for label, spec, _cat, w, d in column_specs(storey):
        x, y = G[label]
        rect_center(msp, x, y, w, d, ox, oy, "GTJ-柱")
        T(msp, f"{spec} @{label}", x + 0.15, y + 0.65, ox, oy, "GTJ-柱", h=150)


# ---------------------------------------------------------------- 梁平法
def beam_specs(storey: str) -> List[Tuple[str, str, str]]:
    """返回 [(name, spec_without_at, '@a-b')]；覆盖 KL/WKL/L/LL/QL/GL/JCL。"""
    if storey == "RF":
        edges = [("A1", "B1"), ("B1", "B2"), ("A1", "A2"), ("A2", "B2")]
        return [(f"WKL{i}", "300×700 4C25;4C25 C8@100/200(2) G4C12", f"{a}-{b}")
                for i, (a, b) in enumerate(edges, 1)]
    out: List[Tuple[str, str, str]] = []
    counters = {"KL": 0, "L": 0, "LL": 0, "QL": 0, "GL": 0}
    for i, (a, b) in enumerate(ALL_EDGES):
        # 不同楼层用不同位置轮换梁类型；同一层每条边只归属一种类型
        if i in (5, 12, 20, 27):
            idx = counters["L"] + 1; counters["L"] = idx
            out.append((f"L{idx}", "250×550 2C20;4C22 C8@200(2)", f"{a}-{b}"))
        elif i in (18, 19):
            idx = counters["LL"] + 1; counters["LL"] = idx
            out.append((f"LL{idx}", "200×600 4C20;4C20 C8@100(2) G2C12", f"{a}-{b}"))
        elif i in (24, 25):
            idx = counters["QL"] + 1; counters["QL"] = idx
            out.append((f"QL{idx}", "200×300 4C14 C6@200(2)", f"{a}-{b}"))
        elif i in (28,):
            idx = counters["GL"] + 1; counters["GL"] = idx
            out.append((f"GL{idx}", "200×300 2C14;3C18 C6@200(2)", f"{a}-{b}"))
        else:
            idx = counters["KL"] + 1; counters["KL"] = idx
            sec = "300×700 4C25;6C25 C8@100/200(2) G4C12" if idx % 3 else "300×650 4C22;5C22 C8@100/200(2)"
            out.append((f"KL{idx}", sec, f"{a}-{b}"))
    return out


def emit_beams(msp, storey: str, ox: float, oy: float) -> None:
    for name, spec, rng in beam_specs(storey):
        a, b = rng.split("-")
        x1, y1 = G[a]; x2, y2 = G[b]
        line(x1, y1, x2, y2, ox, oy, "GTJ-梁", msp)
        T(msp, f"{name} {spec} @{rng}", (x1 + x2) / 2, (y1 + y2) / 2 + 0.35, ox, oy, "GTJ-梁", h=145)


# ---------------------------------------------------------------- 板平法
def emit_slabs(msp, storey: str, ox: float, oy: float) -> None:
    if storey == "RF":
        x1, y1 = G["A1"]; x2, y2 = G["B2"]
        rect(msp, min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), ox, oy, "GTJ-板")
        T(msp, "WB1 h=120 B:C8@150;T:C8@150 @A1-B2", (x1 + x2) / 2, (y1 + y2) / 2, ox, oy, "GTJ-板", h=170)
        return
    idx = 0
    for n1, n2 in zip(["1", "2", "3"], ["2", "3", "4"]):
        for a, b in zip(["A", "B", "C", "D"], ["B", "C", "D", "E"]):
            idx += 1
            g1, g2 = f"{a}{n1}", f"{b}{n2}"
            x1, y1 = G[g1]; x2, y2 = G[g2]
            x0, y0 = min(x1, x2), min(y1, y2)
            w, d = abs(x2 - x1), abs(y2 - y1)
            rect(msp, x0, y0, w, d, ox, oy, "GTJ-板")
            nm = "XB1" if (storey == "F4" and idx == 12) else f"LB{idx}"
            T(msp, f"{nm} h={120 if storey != 'F1' else 150} B:C8@150;T:C8@150 @{g1}-{g2}",
              x0 + w / 2, y0 + d / 2, ox, oy, "GTJ-板", h=155)


# ---------------------------------------------------------------- 安装专业
def _mep_draw(msp, specs, ox, oy) -> None:
    for layer, spec in specs:
        tokens = spec.split()
        rng = tokens[-1]
        a, b = rng.split("-")
        ga = a.split("(")[0]; gb = b.split("(")[0]
        x1, y1 = G[ga]; x2, y2 = G[gb]
        line(x1, y1, x2, y2, ox, oy, layer, msp)
        T(msp, spec, (x1 + x2) / 2, (y1 + y2) / 2 + 0.22, ox, oy, layer, h=155)


def emit_riser_marker(msp, label: str, grid: str, ox: float, oy: float, layer: str) -> None:
    """v2.7：平面图立管标记——“圆圈 + 编号 管径 [材质] 立管 @轴号”，与 GQI 平面立管表达一致。"""
    x, y = G[grid]
    msp.add_circle(L(x, y, ox, oy), radius=320, dxfattribs={"layer": layer})
    T(msp, label, x + 0.35, y + 0.55, ox, oy, layer, h=135, align=TextEntityAlignment.MIDDLE_LEFT)


def emit_water_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 0.3, 2)
    specs = [
        ("GQI-给水", f"JL-1 DN50 A1({z})-D1({z})"),
        ("GQI-给水", f"JL-1 DN50 D1({z})-D4({z})"),
        ("GQI-给水", f"JL-2 De32 A1({z})-B1({z})"),
        ("GQI-排水", f"WL-1 DN100 B1({z - 0.15})-B3({z - 0.15})"),
        ("GQI-排水", f"WL-2 De75 E1({z - 0.15})-E2({z - 0.15})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    # 平面立管标记（每层均标注；提取时按系统编号合并为一根跨层立管）
    emit_riser_marker(msp, "JL-1 DN50 立管 @A1", "A1", ox, oy, "GQI-给水")
    emit_riser_marker(msp, "JL-2 De32 立管 @B1", "B1", ox, oy, "GQI-给水")
    emit_riser_marker(msp, "WL-1 De110 立管 @B3", "B3", ox, oy, "GQI-排水")
    emit_riser_marker(msp, "WL-2 De75 立管 @E2", "E2", ox, oy, "GQI-排水")
    if storey == "F1":
        ex, ey = G["E4"]
        T(msp, "SB1 生活水泵 1200×800×1400 @E4 z=0.0", ex - 1.0, ey - 0.8, ox, oy, "GQI-设备", h=150)


def emit_fire_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 1.1, 2)
    specs = [
        ("GQI-消防", f"XL-1 DN150 A1({z})-E1({z})"),
        ("GQI-消防", f"XL-2 DN65 A2({z})-A4({z})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    emit_riser_marker(msp, "XL-1 DN150 镀锌钢管 立管 @E1", "E1", ox, oy, "GQI-消防")
    emit_riser_marker(msp, "XL-2 DN65 立管 @A2", "A2", ox, oy, "GQI-消防")
    if storey in ("F1", "F2"):
        T(msp, f"ZJF{1 if storey == 'F1' else 2} DN{100 if storey == 'F1' else 80} @D1 z={z}", 13.5, 2.2, ox, oy, "GQI-阀门", h=160)


def emit_hvac_water(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.0, 2)
    specs = [
        ("GQI-空调水", f"KT-1 DN80 A2({z})-D2({z})"),
        ("GQI-空调水", f"KT-1 DN80 D2({z})-D4({z})"),
        ("GQI-空调水", f"KT-2 DN50 B1({z + 0.05})-E1({z + 0.05})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    emit_riser_marker(msp, "KT-1 DN80 立管 @D2", "D2", ox, oy, "GQI-空调水")


def emit_hvac_duct(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.0, 2)
    specs = [
        ("GQI-空调风", f"KT-F1 1000×400 A1({z})-C1({z})"),
        ("GQI-空调风", f"KT-F2 800×320 C1({z})-E1({z})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    bx, by = G["B1"]
    T(msp, f"KT1 空调机组 2400×1600×1800 @B1 z={st['elev']}", bx + 1.2, by + 1.4, ox, oy, "GQI-设备", h=160)


def emit_smoke_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.1, 2)
    _mep_draw(msp, [("GQI-防排烟", f"PY-1 1000×500 A3({z})-E3({z})")], ox, oy)
    ex, ey = G["E1"]
    T(msp, f"PYF1 排烟风机 1600×1200×1500 @E1 z={st['elev']}", ex, ey + 1.2, ox, oy, "GQI-设备", h=160)


def emit_vent_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.15, 2)
    _mep_draw(msp, [("GQI-通风", f"TF-1 800×400 B4({z})-E4({z})")], ox, oy)


def emit_elec_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.0, 2)
    specs = [
        ("GQI-强电", f"AL1-TR 300×100 A1({z})-D1({z})"),
        ("GQI-强电", f"AL1-TR 300×100 D1({z})-D3({z})"),
        ("GQI-配管", f"AL1-WL PC25 A1({z - 0.2})-E1({z - 0.2})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    ax, ay = G["A1"]
    T(msp, f"AL1 配电箱 800×600×1200 @A1 z={round(st['elev'] + 1.4, 2)}", ax + 0.9, ay + 0.8, ox, oy, "GQI-设备", h=155)
    ex, ey = G["E1"]
    T(msp, f"AL2 配电箱 600×500×1000 @E1 z={round(st['elev'] + 1.4, 2)}", ex - 0.5, ey + 1.0, ox, oy, "GQI-设备", h=155)


def emit_weak_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.1, 2)
    specs = [
        ("GQI-弱电", f"RD1-TR 100×50 A2({z})-D2({z})"),
        ("GQI-配管", f"RD1-WL PC20 B1({z - 0.2})-B4({z - 0.2})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    bx, by = G["B1"]
    T(msp, f"RD1 弱电箱 600×400×800 @B1 z={round(st['elev'] + 1.5, 2)}", bx + 0.8, by + 1.0, ox, oy, "GQI-设备", h=155)


def emit_fire_alarm_plan(msp, storey: str, ox: float, oy: float) -> None:
    st = STOREY_BY_ID[storey]
    z = round(st["elev"] + 3.2, 2)
    specs = [
        ("GQI-火灾报警", f"FAS-TR 100×50 A3({z})-D3({z})"),
        ("GQI-配管", f"FAS-WL PC20 A3({z - 0.2})-E3({z - 0.2})"),
    ]
    _mep_draw(msp, specs, ox, oy)
    ax, ay = G["A3"]
    T(msp, f"FAS1 消防控制主机 800×600×1800 @A3 z={round(st['elev'] + 1.2, 2)}", ax + 1.0, ay + 0.8, ox, oy, "GQI-设备", h=155)


def emit_water_sys(msp, storey: str, ox: float, oy: float) -> None:
    # v2.7：系统图立管改为“编号 + 管径 + 起终标高 + 立管”，更接近真实系统图/GQI 水系统图
    T(msp, "JL-1 DN50 0.000~15.000 立管", 3.0, 11.2, ox, oy, "GQI-给水", h=200)
    T(msp, "JL-2 De32 0.000~15.000 立管", 12.0, 11.2, ox, oy, "GQI-给水", h=200)
    T(msp, "WL-1 De110 0.000~15.000 立管", 6.0, 10.6, ox, oy, "GQI-排水", h=200)
    T(msp, "给水/排水立管系统示意（复杂综合楼）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=280)


def emit_drain_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "WL-2 De75 0.000~15.000 立管", 10.0, 11.2, ox, oy, "GQI-排水", h=200)
    T(msp, "排水系统示意（WL-2 立管）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=280)


def emit_fire_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "XL-1 DN150 0.000~15.000 立管 镀锌钢管", 3.0, 11.2, ox, oy, "GQI-消防", h=200)
    T(msp, "XL-2 DN65 0.000~15.000 立管", 12.0, 11.2, ox, oy, "GQI-消防", h=200)
    T(msp, "消防系统示意（XL-1/XL-2 立管）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=280)


def emit_hvac_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KT-1 DN80 0.000~15.000 立管 焊接钢管", 4.0, 11.2, ox, oy, "GQI-空调水", h=200)
    T(msp, "空调水系统示意（KT-1 立管）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=280)


def emit_elec_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "AL1 配电箱 800×600×1200 @A1 z=1.4", 2.5, 9.0, ox, oy, "GQI-设备", h=200)
    T(msp, "AL1-TR 300×100 A1(3.0)-A1(15.0)", 4.0, 7.0, ox, oy, "GQI-强电", h=200)
    T(msp, "强电配电系统示意（AL1/AL2 总配电箱）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=280)


def emit_fire_alarm_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "火灾自动报警系统示意（FAS1 消防控制主机）", 9.0, 14.0, ox, oy, "GTJ-轴网", h=280)
    T(msp, "FAS1 消防控制主机 800×600×1800 @A3 z=1.2", 4.0, 9.0, ox, oy, "GQI-设备", h=200)


# ---------------------------------------------------------------- 图纸清单
SHEETS: List[Tuple[str, str, str, str, str, Callable]] = []


def _add_sheets() -> None:
    # 建筑平面 5 张
    for i, (sid, title) in enumerate([
        ("建施-01", "一层平面图"), ("建施-02", "二层平面图"), ("建施-03", "三层平面图"),
        ("建施-04", "四层平面图"), ("建施-05", "屋面层建筑平面图"),
    ]):
        storey = [s[0] for s in STOREYS if s[0] != "BASE"][i]
        SHEETS.append((sid, title, "建筑", "GTJ-墙", storey, emit_arch))

    # 结构 16 张
    SHEETS.append(("结施-01", "基础平面布置图", "结构", "GTJ-基础", "BASE", lambda m, s, ox, oy: emit_foundation(m, ox, oy)))
    for i, (sid, title) in enumerate([
        ("结施-02", "一层柱平法施工图"), ("结施-03", "二层柱平法施工图"),
        ("结施-04", "三层柱平法施工图"), ("结施-05", "四层柱平法施工图"),
        ("结施-06", "屋面层柱平法施工图"),
    ]):
        storey = [s[0] for s in STOREYS if s[0] != "BASE"][i]
        SHEETS.append((sid, title, "结构", "GTJ-柱", storey, emit_columns))
    for i, (sid, title) in enumerate([
        ("结施-07", "一层梁平法施工图"), ("结施-08", "二层梁平法施工图"),
        ("结施-09", "三层梁平法施工图"), ("结施-10", "四层梁平法施工图"),
        ("结施-11", "屋面层梁平法施工图"),
    ]):
        storey = [s[0] for s in STOREYS if s[0] != "BASE"][i]
        SHEETS.append((sid, title, "结构", "GTJ-梁", storey, emit_beams))
    for i, (sid, title) in enumerate([
        ("结施-12", "一层板平法施工图"), ("结施-13", "二层板平法施工图"),
        ("结施-14", "三层板平法施工图"), ("结施-15", "四层板平法施工图"),
        ("结施-16", "屋面层板平法施工图"),
    ]):
        storey = [s[0] for s in STOREYS if s[0] != "BASE"][i]
        SHEETS.append((sid, title, "结构", "GTJ-板", storey, emit_slabs))

    # 安装 4 层 × 9 张 = 36 张
    per_floor = [
        ("水施", "给排水平面图", "给排水", "GQI-给水", emit_water_plan),
        ("水施", "消防平面图", "给排水", "GQI-消防", emit_fire_plan),
        ("暖施", "空调水平面图", "暖通", "GQI-空调水", emit_hvac_water),
        ("暖施", "空调风管平面图", "暖通", "GQI-空调风", emit_hvac_duct),
        ("暖施", "防排烟平面图", "暖通", "GQI-防排烟", emit_smoke_plan),
        ("暖施", "通风平面图", "暖通", "GQI-通风", emit_vent_plan),
        ("电施", "照明平面图", "电气", "GQI-强电", emit_elec_plan),
        ("电施", "弱电平面图", "电气", "GQI-弱电", emit_weak_plan),
        ("电施", "火灾自动报警平面图", "电气", "GQI-火灾报警", emit_fire_alarm_plan),
    ]
    seq: Dict[str, int] = {}
    for floor_cn, storey in [("一层", "F1"), ("二层", "F2"), ("三层", "F3"), ("四层", "F4")]:
        for prefix, suffix, disc, layer, func in per_floor:
            seq[prefix] = seq.get(prefix, 0) + 1
            no = f"{prefix}-{seq[prefix]:02d}"
            SHEETS.append((no, f"{floor_cn}{suffix}", disc, layer, storey, func))

    # 系统图 6 张（给排水/消防/暖通/电气/火灾报警）
    sys_sheets = [
        ("水施-90", "给水系统图", "给排水", "GQI-给水", emit_water_sys),
        ("水施-91", "排水系统图", "给排水", "GQI-排水", emit_drain_sys),
        ("水施-92", "消防系统图", "给排水", "GQI-消防", emit_fire_sys),
        ("暖施-90", "空调水系统图", "暖通", "GQI-空调水", emit_hvac_sys),
        ("电施-90", "强电配电系统图", "电气", "GQI-强电", emit_elec_sys),
        ("电施-91", "火灾自动报警系统图", "电气", "GQI-火灾报警", emit_fire_alarm_sys),
    ]
    for no, title, disc, layer, func in sys_sheets:
        SHEETS.append((no, title, disc, layer, "F1", func))


_add_sheets()

LAYERS = [
    "图框", "图签", "图名", "轴网", "GTJ-轴网", "GTJ-柱", "GTJ-梁", "GTJ-板", "GTJ-墙", "GTJ-基础",
    "GTJ-基础梁", "GTJ-门", "GTJ-窗", "GTJ-楼梯", "GQI-给水", "GQI-排水", "GQI-消防", "GQI-空调水",
    "GQI-空调风", "GQI-防排烟", "GQI-通风", "GQI-强电", "GQI-弱电", "GQI-火灾报警", "GQI-配管",
    "GQI-设备", "GQI-阀门", "设计说明",
]


def build_complex_building(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    for name in LAYERS:
        if name not in doc.layers:
            doc.layers.add(name)
    msp = doc.modelspace()
    for i, (no, title, disc, layer, storey, func) in enumerate(SHEETS):
        row, col = divmod(i, 3)
        ox, oy = col * (W + GAP), -row * (H + GAP)
        spec = {"title": title, "no": no, "discipline": disc, "layer": layer, "texts": [], "note": "1:100"}
        add_sheet(msp, doc, (ox, oy), spec, block_frame=False)
        draw_grid(msp, ox, oy)
        func(msp, storey, ox, oy)
        if no == "结施-02":
            emit_civil_notes(msp, ox, oy)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(path))
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="生成四层框架-剪力墙综合楼 63 张复杂验证 CAD 图纸")
    ap.add_argument("--out", default="/tmp/complex_building.dxf")
    args = ap.parse_args()
    p = build_complex_building(Path(args.out))
    print(f"已生成 {len(SHEETS)} 张复杂验证图纸：{p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())