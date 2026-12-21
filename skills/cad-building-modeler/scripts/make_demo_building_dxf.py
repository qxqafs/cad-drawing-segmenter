#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_demo_building_dxf.py — 生成 23 张“两层框架建筑”演示图纸（DWG/DXF 输入，v2.8.0）

图纸内容：
  建筑：一层/二层平面（剪力墙 Q、砌体墙 MQ、门 M、窗 C、楼梯 LT、轴网 A-D / 1-3）
  结构：基础（DJ 独立基础、JCL 基础梁）、一/二层柱（KZ 框架柱）、梁（KL/WKL 框架梁）、板（LB/WB）
  给排水：给水系统图、一/二层给排水平面图、消防平面图（JL/WL/XL）
  电气：强电配电系统图、一/二层照明平面图、弱电平面图（AL/RD 配电箱、桥架、配管）
  暖通：空调水系统图、一/二层空调水平面图、一/二层空调风管平面图、防排烟平面图（KT/PY）

标注语法（也是 cad_extract.py 的自动识别语法；真实图纸可改由 AI 生成 model_spec.json）：
  柱   KZ1 500×500 4C25 C8@100/200(2) @A1
  基础 DJ01 2000×2000×600 C12@150 @A1
  基础梁 JCL1 300×700 4C25;4C25 C8@100/200(2) @A1-B1
  梁   KL1(1) 300×700 4C25;6C25 C8@100/200(2) @A1-B1
  板   LB1 h=120 B:C8@150;T:C8@150 @A1-B2
  墙   Q1 200 3.6 V:C10@200 H:C8@200 @A1-A3 ;  MQ1 200 3.6 @A1-D1
  门窗 M1021 1000×2100 @B1 或 @A1-B1
  楼梯 LT1 2400×2800 150 @B1
  管道 JL-1 DN50 A1(0.3)-B1(0.3)        图层 GQI-给水/排水/消防/空调水
  风管 KT-F1 800×400 A1(3.0)-C1(3.0)    图层 GQI-空调风/防排烟/通风
  桥架 AL1-TR 200×100 A1(3.0)-B1(3.0)   图层 GQI-强电/弱电/火灾报警
  配管 AL1-WL PC25 A1(2.8)-C1(2.8)      图层 GQI-配管/强电/弱电
  设备 AL1 配电箱 800×600×1200 @A1 z=1.4 图层 GQI-设备
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

SCRIPT_DIR = Path(__file__).resolve().parent
SEG_SCRIPTS = SCRIPT_DIR.parent.parent / "cad-drawing-segmenter" / "scripts"
if str(SEG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SEG_SCRIPTS))
from make_demo_dxf import GAP, H, W, add_sheet  # noqa: E402

GRID_X = {"A": 0.0, "B": 4.0, "C": 8.0, "D": 12.0}
GRID_Y = {"1": 0.0, "2": 4.0, "3": 8.0}
G = {f"{a}{n}": (x, y) for a, x in GRID_X.items() for n, y in GRID_Y.items()}
STOREYS = [("F1", "一层", 0.0, 3.6), ("F2", "二层", 3.6, 3.6)]
LOCAL_ORIGIN = (8000.0, 10000.0)  # 图纸局部坐标：A1 轴交点 (mm)


def L(x: float, y: float, ox: float, oy: float) -> Tuple[float, float]:
    return (ox + LOCAL_ORIGIN[0] + x * 1000.0, oy + LOCAL_ORIGIN[1] + y * 1000.0)


def T(msp, text: str, x: float, y: float, ox: float, oy: float, layer: str, h: float = 260.0, align=TextEntityAlignment.MIDDLE_CENTER):
    t = msp.add_text(text, height=h, dxfattribs={"layer": layer})
    t.set_placement(L(x, y, ox, oy), align=align)


def draw_grid(msp, ox: float, oy: float) -> None:
    for a, x in GRID_X.items():
        msp.add_line(L(x, -0.8, ox, oy), L(x, 8.8, ox, oy), dxfattribs={"layer": "GTJ-轴网"})
    for n, y in GRID_Y.items():
        msp.add_line(L(-0.8, y, ox, oy), L(12.8, y, ox, oy), dxfattribs={"layer": "GTJ-轴网"})
    for label, (x, y) in G.items():
        T(msp, label, x, y, ox, oy, "GTJ-轴网", h=170)


def rect(msp, x, y, w, d, ox, oy, layer):
    p = L(x, y, ox, oy)
    pts = [p, (p[0] + w * 1000, p[1]), (p[0] + w * 1000, p[1] + d * 1000), (p[0], p[1] + d * 1000)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})


def line(x1, y1, x2, y2, ox, oy, layer, msp):
    msp.add_line(L(x1, y1, ox, oy), L(x2, y2, ox, oy), dxfattribs={"layer": layer})


def columns_for_storey(storey: str) -> List[str]:
    out = []
    for label, (x, y) in G.items():
        interior = label in ("B2", "C2")
        if interior:
            out.append(f"KZ2 600×600 8C25 C10@100/200(3) @{label}")
        else:
            out.append(f"KZ1 500×500 4C25 C8@100/200(2) @{label}")
    return out


X_BEAMS = [
    ("KL1", "A1", "B1"), ("KL2", "B1", "C1"), ("KL3", "C1", "D1"),
    ("KL4", "A2", "B2"), ("KL5", "B2", "C2"), ("KL6", "C2", "D2"),
    ("KL7", "A3", "B3"), ("KL8", "B3", "C3"), ("KL9", "C3", "D3"),
    ("KL10", "A1", "A2"), ("KL11", "A2", "A3"), ("KL12", "B1", "B2"), ("KL13", "B2", "B3"),
    ("KL14", "C1", "C2"), ("KL15", "C2", "C3"), ("KL16", "D1", "D2"), ("KL17", "D2", "D3"),
]
SLABS = [
    ("LB1", "A1", "B2"), ("LB2", "B1", "C2"), ("LB3", "C1", "D2"),
    ("LB4", "A2", "B3"), ("LB5", "B2", "C3"), ("LB6", "C2", "D3"),
]


def emit_arch(msp, storey: str, ox: float, oy: float) -> None:
    elev = 0.0 if storey == "F1" else 3.6
    # 墙体（剪力墙 + 砌体墙）
    walls = [
        (f"Q{'1' if storey == 'F1' else '2'} 200 3.6 V:C10@200 H:C8@200", "A1", "A3", "GTJ-墙"),
        ("MQ1 200 3.6", "A1", "D1", "GTJ-墙"), ("MQ2 200 3.6", "D1", "D3", "GTJ-墙"),
        ("MQ3 200 3.6", "A3", "D3", "GTJ-墙"), ("MQ4 200 3.6", "B2", "C2", "GTJ-墙"),
    ]
    for spec, a, b, layer in walls:
        x1, y1 = G[a]; x2, y2 = G[b]
        line(x1, y1, x2, y2, ox, oy, layer, msp)
        T(msp, f"{spec} @{a}-{b}", (x1 + x2) / 2 + 0.15, (y1 + y2) / 2 + 0.35, ox, oy, layer, h=200)
    # 门窗（宿主墙：按 @起-止 或 @网格点 自动寻找最近墙）
    doors = ["M1021 1000×2100 @B1" if storey == "F1" else "M1521 1500×2100 @B1", "M0921 900×2100 @B2-C2"]
    wins = ["C1518 1500×1800 @A1-A2", "C1818 1800×1800 @D1-D3", "C1518 1500×1800 @A3-D3"]
    for spec in doors:
        T(msp, spec, 3.0, -0.6 if "B1" in spec else 4.5, ox, oy, "GTJ-门", h=200)
    for spec in wins:
        T(msp, spec, 0.6, 2.2, ox, oy, "GTJ-窗", h=200)
    # 楼梯
    rect(msp, 4.0, 1.0, 2.4, 2.8, ox, oy, "GTJ-楼梯")
    T(msp, f"LT{'1' if storey == 'F1' else '2'} 2400×2800 150 @B1", 5.2, 2.4, ox, oy, "GTJ-楼梯", h=200)
    T(msp, f"{storey} 建筑平面示意（墙/门/窗/楼梯）", 6.0, 9.2, ox, oy, "GTJ-轴网", h=320)


def emit_foundation(msp, ox: float, oy: float) -> None:
    for label, (x, y) in G.items():
        if label in ("B2", "C2"):
            rect(msp, x - 1.2, y - 1.2, 2.4, 2.4, ox, oy, "GTJ-基础")
            T(msp, f"DJ02 2400×2400×700 C14@150 @{label}", x, y + 1.5, ox, oy, "GTJ-基础", h=190)
        else:
            rect(msp, x - 1.0, y - 1.0, 2.0, 2.0, ox, oy, "GTJ-基础")
            T(msp, f"DJ01 2000×2000×600 C12@150 @{label}", x, y + 1.3, ox, oy, "GTJ-基础", h=180)
    fbeams = [("A1", "B1"), ("B1", "C1"), ("C1", "D1"), ("A1", "A2"), ("A2", "A3")]
    for i, (a, b) in enumerate(fbeams, 1):
        x1, y1 = G[a]; x2, y2 = G[b]
        line(x1, y1, x2, y2, ox, oy, "GTJ-基础梁", msp)
        T(msp, f"JCL{i} 300×700 4C25;4C25 C8@100/200(2) @{a}-{b}", (x1 + x2) / 2, (y1 + y2) / 2 - 0.45, ox, oy, "GTJ-基础梁", h=180)


def emit_columns(msp, storey: str, ox: float, oy: float) -> None:
    for spec in columns_for_storey(storey):
        # 从标签 @A1 取坐标
        label = spec.rsplit("@", 1)[-1]
        x, y = G[label]
        rect(msp, x - 0.3, y - 0.3, 0.6, 0.6, ox, oy, "GTJ-柱")
        T(msp, spec, x + 0.2, y + 0.8, ox, oy, "GTJ-柱", h=180)


def emit_beams(msp, storey: str, ox: float, oy: float) -> None:
    prefix = "KL" if storey == "F1" else "WKL"
    for i, (nm, a, b) in enumerate(X_BEAMS, 1):
        x1, y1 = G[a]; x2, y2 = G[b]
        line(x1, y1, x2, y2, ox, oy, "GTJ-梁", msp)
        name = f"{prefix}{i}(1)"
        if prefix == "KL":
            spec = f"{name} 300×700 4C25;6C25 C8@100/200(2)"
        else:
            spec = f"{name} 300×650 4C25;4C25 C8@100/200(2)"
        T(msp, f"{spec} @{a}-{b}", (x1 + x2) / 2, (y1 + y2) / 2 + 0.35, ox, oy, "GTJ-梁", h=175)


def emit_slabs(msp, storey: str, ox: float, oy: float) -> None:
    prefix = "LB" if storey == "F1" else "WB"
    names = [f"{prefix}{i}" for i in range(1, 7)]
    for nm, (_, a, b) in zip(names, SLABS):
        x1, y1 = G[a]; x2, y2 = G[b]
        x0, y0 = min(x1, x2), min(y1, y2)
        w, d = abs(x2 - x1), abs(y2 - y1)
        rect(msp, x0, y0, w, d, ox, oy, "GTJ-板")
        T(msp, f"{nm} h=120 B:C8@150;T:C8@150 @{a}-{b}", x0 + w / 2, y0 + d / 2, ox, oy, "GTJ-板", h=185)


def emit_water_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "JL-1 DN50 A1(0.0)-A1(7.2)", 2.0, 7.0, ox, oy, "GQI-给水", h=220)
    T(msp, "JL-2 DN32 D1(0.0)-D1(7.2)", 10.0, 7.0, ox, oy, "GQI-给水", h=220)
    T(msp, "WL-1 DN100 B1(0.0)-B1(7.2)", 5.0, 7.0, ox, oy, "GQI-排水", h=220)
    T(msp, "给水/排水立管系统示意（JL/WL）", 6.0, 9.2, ox, oy, "GTJ-轴网", h=320)


def emit_water_plan(msp, storey: str, ox: float, oy: float) -> None:
    z = 0.3 if storey == "F1" else 3.9
    zf = 3.0 if storey == "F1" else 6.6
    labels = [
        ("GQI-给水", f"JL-1 DN50 A1({z})-B1({z})"),
        ("GQI-给水", f"JL-1 DN50 B1({z})-B2({z})"),
        ("GQI-排水", f"WL-1 DN100 B1({z-0.15})-C1({z-0.15})"),
        ("GQI-排水", f"WL-1 DN100 C1({z-0.15})-C2({z-0.15})"),
        ("GQI-消防", f"XL-1 DN100 A1({zf})-D1({zf})"),
        ("GQI-消防", f"XL-1 DN100 D1({zf})-D3({zf})"),
    ]
    if storey == "F2":
        labels += [("GQI-给水", f"JL-2 DN32 D1({z})-D3({z})"), ("GQI-排水", f"WL-1 DN100 B1({z-0.15})-C1({z-0.15})")]
    for i, (layer, spec) in enumerate(labels):
        # 从标签中取起止网格画线
        rng = spec.split()[-1]
        a, b = rng.split("-")
        ga = a.split("(")[0]; gb = b.split("(")[0]
        x1, y1 = G[ga]; x2, y2 = G[gb]
        line(x1, y1, x2, y2, ox, oy, layer, msp)
        T(msp, spec, (x1 + x2) / 2, (y1 + y2) / 2 + 0.25 + i * 0.02, ox, oy, layer, h=195)
    if storey == "F1":
        T(msp, "ZJF1 DN100 @A1", 1.0, 1.2, ox, oy, "GQI-阀门", h=180)


def emit_fire_plan(msp, ox: float, oy: float) -> None:
    line(0, 0, 8, 0, ox, oy, "GQI-消防", msp)
    T(msp, "XL-2 DN65 A1(1.1)-C1(1.1)", 4.0, 0.4, ox, oy, "GQI-消防", h=200)
    T(msp, "喷淋支管：仅示意，未纳入本次三维模型", 6.0, 9.2, ox, oy, "GTJ-轴网", h=300)


def emit_elec_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "AL1 配电箱 800×600×1200 @A1 z=1.4", 2.5, 2.0, ox, oy, "GQI-设备", h=220)
    T(msp, "AL1-WL PC25 A1(1.4)-A1(7.2)", 2.5, 4.5, ox, oy, "GQI-配管", h=220)
    T(msp, "强电配电系统示意（AL1 总配电箱）", 6.0, 9.2, ox, oy, "GTJ-轴网", h=320)


def emit_elec_plan(msp, storey: str, ox: float, oy: float) -> None:
    z = 3.0 if storey == "F1" else 6.6
    rng = f"A1({z})-B1({z})" if storey == "F1" else f"A1({z})-B1({z})"
    layer = "GQI-强电"
    line(0, 0, 4, 0, ox, oy, layer, msp)
    T(msp, f"AL1-TR 200×100 {rng}", 2.0, -0.4 if storey == "F1" else 3.8, ox, oy, layer, h=190)
    line(4, 0, 4, 4, ox, oy, layer, msp)
    T(msp, f"AL1-TR 200×100 B1({z})-B2({z})", 4.5, 2.0, ox, oy, layer, h=190)
    zc = 2.8 if storey == "F1" else 6.4
    line(0, 0, 8, 0, ox, oy, "GQI-配管", msp)
    T(msp, f"AL1-WL PC25 A1({zc})-C1({zc})", 4.0, 0.45, ox, oy, "GQI-配管", h=190)


def emit_weak_plan(msp, ox: float, oy: float) -> None:
    line(0, 0, 8, 0, ox, oy, "GQI-弱电", msp)
    T(msp, "RD1-TR 100×50 A1(3.1)-C1(3.1)", 4.0, 0.35, ox, oy, "GQI-弱电", h=195)
    T(msp, "RD1 弱电箱 600×400×800 @A1 z=1.5", 2.0, 1.5, ox, oy, "GQI-设备", h=195)


def emit_hvac_sys(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KT-1 DN80 A1(0.0)-A1(7.2)", 2.0, 7.0, ox, oy, "GQI-空调水", h=220)
    T(msp, "KT-2 DN50 D1(0.0)-D1(7.2)", 10.0, 7.0, ox, oy, "GQI-空调水", h=220)
    T(msp, "空调水系统示意（KT-1/KT-2 立管）", 6.0, 9.2, ox, oy, "GTJ-轴网", h=320)


def emit_hvac_plan(msp, storey: str, ox: float, oy: float) -> None:
    z = 3.0 if storey == "F1" else 6.5
    if storey == "F1":
        specs = [
            ("GQI-空调水", f"KT-1 DN80 A1({z})-D1({z})"),
            ("GQI-空调水", f"KT-1 DN80 D1({z})-D3({z})"),
            ("GQI-空调水", f"KT-2 DN50 A1({z+0.05})-C1({z+0.05})"),
        ]
    else:
        specs = [("GQI-空调水", f"KT-1 DN80 A1({z})-D1({z})")]
    for layer, spec in specs:
        rng = spec.split()[-1]
        a, b = rng.split("-")
        x1, y1 = G[a.split("(")[0]]; x2, y2 = G[b.split("(")[0]]
        line(x1, y1, x2, y2, ox, oy, layer, msp)
        T(msp, spec, (x1 + x2) / 2, (y1 + y2) / 2 - 0.3, ox, oy, layer, h=190)


def emit_hvac_duct(msp, storey: str, ox: float, oy: float) -> None:
    z = 3.0 if storey == "F1" else 6.5
    specs = [("GQI-空调风", f"KT-F{'1' if storey == 'F1' else '2'} 800×400 A1({z})-C1({z})")]
    if storey == "F1":
        specs.append(("GQI-空调风", f"KT-F1B 630×320 C1({z})-D1({z})"))
        T(msp, "KT1 空调机组 2000×1500×1800 @A1 z=0.0", 2.0, 1.6, ox, oy, "GQI-设备", h=195)
    else:
        T(msp, "KT2 空调机组 2000×1500×1800 @A1 z=3.6", 2.0, 4.8, ox, oy, "GQI-设备", h=195)
    for layer, spec in specs:
        rng = spec.split()[-1]
        a, b = rng.split("-")
        x1, y1 = G[a.split("(")[0]]; x2, y2 = G[b.split("(")[0]]
        line(x1, y1, x2, y2, ox, oy, layer, msp)
        T(msp, spec, (x1 + x2) / 2, (y1 + y2) / 2 + 0.35, ox, oy, layer, h=185)


def emit_smoke_plan(msp, ox: float, oy: float) -> None:
    line(0, 0, 12, 0, ox, oy, "GQI-防排烟", msp)
    T(msp, "PY-1 800×500 A1(3.1)-D1(3.1)", 6.0, 0.4, ox, oy, "GQI-防排烟", h=200)
    T(msp, "PYF1 排烟风机 1500×1200×1500 @D1 z=0.0", 10.0, 1.4, ox, oy, "GQI-设备", h=195)


# (no, title, discipline, layer, storey, emitter)
SHEETS: List[Tuple[str, str, str, str, str, Callable]] = [
    ("建施-01", "一层平面图", "建筑", "GTJ-墙", "F1", emit_arch),
    ("建施-02", "二层平面图", "建筑", "GTJ-墙", "F2", emit_arch),
    ("结施-01", "基础平面布置图", "结构", "GTJ-基础", "F1", lambda m, s, ox, oy: emit_foundation(m, ox, oy)),
    ("结施-02", "一层柱平法施工图", "结构", "GTJ-柱", "F1", emit_columns),
    ("结施-03", "二层柱平法施工图", "结构", "GTJ-柱", "F2", emit_columns),
    ("结施-04", "一层梁平法施工图", "结构", "GTJ-梁", "F1", emit_beams),
    ("结施-05", "二层梁平法施工图", "结构", "GTJ-梁", "F2", emit_beams),
    ("结施-06", "一层板平法施工图", "结构", "GTJ-板", "F1", emit_slabs),
    ("结施-07", "二层板平法施工图", "结构", "GTJ-板", "F2", emit_slabs),
    ("水施-01", "给水系统图", "给排水", "GQI-给水", "F1", emit_water_sys),
    ("水施-02", "一层给排水平面图", "给排水", "GQI-给水", "F1", emit_water_plan),
    ("水施-03", "二层给排水平面图", "给排水", "GQI-给水", "F2", emit_water_plan),
    ("水施-04", "一层消防平面图", "给排水", "GQI-消防", "F1", lambda m, s, ox, oy: emit_fire_plan(m, ox, oy)),
    ("电施-01", "强电配电系统图", "电气", "GQI-强电", "F1", emit_elec_sys),
    ("电施-02", "一层照明平面图", "电气", "GQI-强电", "F1", emit_elec_plan),
    ("电施-03", "二层照明平面图", "电气", "GQI-强电", "F2", emit_elec_plan),
    ("电施-04", "弱电平面图", "电气", "GQI-弱电", "F1", lambda m, s, ox, oy: emit_weak_plan(m, ox, oy)),
    ("暖施-01", "空调水系统图", "暖通", "GQI-空调水", "F1", emit_hvac_sys),
    ("暖施-02", "一层空调水平面图", "暖通", "GQI-空调水", "F1", emit_hvac_plan),
    ("暖施-03", "二层空调水平面图", "暖通", "GQI-空调水", "F2", emit_hvac_plan),
    ("暖施-04", "一层空调风管平面图", "暖通", "GQI-空调风", "F1", emit_hvac_duct),
    ("暖施-05", "二层空调风管平面图", "暖通", "GQI-空调风", "F2", emit_hvac_duct),
    ("暖施-06", "一层防排烟平面图", "暖通", "GQI-防排烟", "F1", lambda m, s, ox, oy: emit_smoke_plan(m, ox, oy)),
]

LAYERS = ["图框", "图签", "图名", "轴网", "GTJ-轴网", "GTJ-柱", "GTJ-梁", "GTJ-板", "GTJ-墙", "GTJ-基础", "GTJ-基础梁",
          "GTJ-门", "GTJ-窗", "GTJ-楼梯", "GQI-给水", "GQI-排水", "GQI-消防", "GQI-空调水", "GQI-空调风",
          "GQI-防排烟", "GQI-强电", "GQI-弱电", "GQI-配管", "GQI-设备", "GQI-阀门"]


def build_demo_building(path: Path) -> Path:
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
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(path))
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="生成两层框架建筑 23 张演示 CAD 图纸")
    ap.add_argument("--out", default="/tmp/demo_building.dxf")
    args = ap.parse_args()
    p = build_demo_building(Path(args.out))
    print(f"已生成 {len(SHEETS)} 张演示图纸：{p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())