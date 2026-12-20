#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_scope_guard_dxf.py — 图纸范围门控 + 误判拦截 + 混层文字回退验证图纸（v2.4.0）

参考 BV1AAkpzZEJb 简介公开做法（4 张结构施工图含 116,312 图元/72 张内装子图；
按图层语义归类；发现误判后改规则重跑：楼梯图中 682 个“柱”归零），全部程序合成验证图：
  1. 26 张图纸（土建 10 + 安装 6 + 内装/详图/系统图/门窗表陷阱 10），同一 3×2 轴网、两层框架；
  2. 正例：柱/墙柱混层、未知图层 0/平法标注的文字回退识别；墙/门窗/楼梯/梁多行集中/板/
     基础/基础梁；给排水管段/阀门、强电配管+设备、通风/防排烟风管、系统图竖向立管；
  3. 陷阱：
     - 6 张内装子图（内装平面/天花/地面铺装/家具/立面×2）含标准 GTJ-柱/墙/门窗/管道标注；
     - 楼梯结构详图含 12 个柱 + 2 梁 + 2 板 + 1 楼梯标注（应全部拦截、该图 0 构件）；
     - 梁柱节点详图、卫生间给水大样图、门窗表、结构总说明；
     - 柱平法图里混入门/板，梁平法图混入柱/门，板图混入墙，基础图混入柱；
     - 系统图里的水平管段/示意文字（应只保留竖向立管与设备，水平段拦截）。

用法：python3 make_scope_guard_dxf.py --out /tmp/scope_guard_building.dxf
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

SCRIPT_DIR = Path(__file__).resolve().parent
SEG_SCRIPTS = SCRIPT_DIR.parent.parent / "cad-drawing-segmenter" / "scripts"
for p in (str(SCRIPT_DIR), str(SEG_SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from make_demo_dxf import GAP, H, W, add_sheet  # noqa: E402
from make_realworld_building_dxf import draw_grid, T  # noqa: E402


def emit_notes(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "结构设计总说明（范围门控验证图）", 6.0, 4.2, ox, oy, "S-说明", h=250)
    T(msp, "楼层表", 6.0, 3.55, ox, oy, "S-楼层表", h=225)
    for i, row in enumerate(["BASE -1.800 1.800", "1F 0.000 4.200", "2F 4.200 3.600"]):
        T(msp, row, 6.0, 3.15 - i * 0.35, ox, oy, "S-楼层表", h=170)
    # 总说明里的标准柱标注：应被图种门控拦截，不能混入模型
    T(msp, "KZ601 500×500 4C25 C8@200(2) @A1", 1.0, 1.0, ox, oy, "GTJ-柱", h=160)


def emit_arch_f1(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "MQ1 200 4.2", 3.0, 0.28, ox, oy, "A-墙体标注", h=160)
    T(msp, "MQ2 200 4.2", 3.0, 5.28, ox, oy, "A-墙体标注", h=160)
    T(msp, "Q1 200 4.2 V:C8@200 H:C8@200 @A1-B1", 0.35, 2.5, ox, oy, "A-墙体标注", h=155)
    T(msp, "M1021 1000×2100 @A1-A2", 3.0, 0.12, ox, oy, "A-门窗标注", h=150)
    T(msp, "C1518 1500×1800 @A1-A2", 1.5, 0.12, ox, oy, "A-门窗标注", h=150)
    T(msp, "LT1 2400×2800 150 @B1", 7.2, 1.8, ox, oy, "GTJ-楼梯", h=160)


def emit_cols_f1(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KZ1 500×500 4C25 C8@100/200(2)", 6.1, 0.55, ox, oy, "S-柱平法标注", h=155)
    # 未知图层 0 / 平法标注：靠文字语法回退为 column
    T(msp, "KZ2 600×600 4C25 C8@100/200(2)", 11.9, 0.6, ox, oy, "0", h=155)
    T(msp, "KZ3 450×450 4C22 C8@200(2)", 0.45, 4.55, ox, oy, "平法标注", h=155)
    # 错误图种陷阱：柱平法图里混入门/板标注 → 应被拦截
    T(msp, "M9998 1000×2100 @A1-A2", 3.0, 1.0, ox, oy, "A-门窗标注", h=150)
    T(msp, "LB99 h=120 C8@150 @A1-B1", 3.0, 2.0, ox, oy, "S-板平法标注", h=150)


def emit_wall_col_f1(msp, storey: str, ox: float, oy: float) -> None:
    # 墙柱混层 GTJ-墙柱：按文字形态分别回退为 wall / column
    T(msp, "Q2 200 4.2 V:C8@200 H:C8@200 @A2-B2", 9.0, 5.3, ox, oy, "GTJ-墙柱", h=155)
    T(msp, "KZ4 500×500 4C25 C8@200(2) @A2", 6.1, 4.5, ox, oy, "GTJ-墙柱", h=155)


def emit_beams_f1(msp, storey: str, ox: float, oy: float) -> None:
    # 多行集中标注（S-梁集中标注）
    T(msp, "KL1(2) 300×700", 1.8, 0.55, ox, oy, "S-梁集中标注", h=155)
    T(msp, "C8@100/200(2)", 1.8, 0.85, ox, oy, "S-梁集中标注", h=155)
    T(msp, "2C25;3C25", 1.8, 1.15, ox, oy, "S-梁集中标注", h=155)
    T(msp, "G4C12", 1.8, 1.45, ox, oy, "S-梁集中标注", h=155)
    # 未知图层 0：靠文字语法回退为 beam（含 @轴号）
    T(msp, "KL2(1) 300×650 C8@100/200(2) 2C25;3C25 @B1-C1", 9.0, 0.5, ox, oy, "0", h=155)
    T(msp, "4C25", 0.7, 0.22, ox, oy, "S-梁原位标注", h=150)
    # 错误图种陷阱：梁图混入柱/门
    T(msp, "KZ99 500×500 4C25 C8@200(2) @A1", 6.5, 1.2, ox, oy, "S-柱平法标注", h=150)
    T(msp, "M9996 1000×2100 @A1-A2", 4.5, 1.1, ox, oy, "A-门窗标注", h=150)


def emit_slabs_f1(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "LB1 h=120 B:C8@150;T:C8@150 @A1-B2", 3.0, 2.5, ox, oy, "S-板平法标注", h=160)
    # 未知图层 0：文字回退 slab
    T(msp, "LB2 h=110 B:C8@150;T:C8@150 @B1-C2", 9.0, 2.5, ox, oy, "0", h=160)
    T(msp, "Q99 200 4.2 V:C8@200 H:C8@200 @A1-B1", 3.0, 1.0, ox, oy, "A-墙体标注", h=150)


def emit_cols_f2(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KZ5 500×500 4C25 C8@100/200(2) @B2", 6.1, 4.5, ox, oy, "S-柱平法标注", h=155)


def emit_beams_f2(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KL5(1) 300×650 C8@100/200(2) 2C25;3C25 @A2-B2", 3.0, 5.32, ox, oy, "S-梁集中标注", h=155)


def emit_slabs_f2(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "LB5 h=120 B:C8@150;T:C8@150 @A1-B2", 3.0, 2.5, ox, oy, "S-板平法标注", h=160)


def emit_foundation(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "DJ01 2400×2400×600 C12@150 @A1", 0.35, 0.35, ox, oy, "S-基础标注", h=160)
    T(msp, "CT1 3000×3000×1000 C14@150 @C2", 11.55, 4.55, ox, oy, "S-基础标注", h=160)
    T(msp, "ZH1 D600 L12000 @B2", 5.8, 4.4, ox, oy, "S-基础标注", h=160)
    T(msp, "JCL1(1) 300×700", 5.55, 2.0, ox, oy, "S-基础梁标注", h=155)
    T(msp, "C8@100/200(2)", 5.55, 2.3, ox, oy, "S-基础梁标注", h=155)
    T(msp, "2C25;3C25", 5.55, 2.6, ox, oy, "S-基础梁标注", h=155)
    # 基础图混入柱 → 拦截
    T(msp, "KZ98 600×600 4C25 C8@200(2) @A1", 3.0, 1.0, ox, oy, "S-柱平法标注", h=150)


def emit_water_plan(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "JL-1 DN50 A1(0.3)-B1(0.3)", 3.0, 0.28, ox, oy, "P-给水管道", h=160)
    T(msp, "WL-1 DN100 B1(-0.15)-C1(-0.15)", 9.0, 0.28, ox, oy, "P-排水管道", h=160)
    T(msp, "ZJF1 DN80 @A1 z=1.0", 0.25, 1.0, ox, oy, "P-阀门", h=155)


def emit_water_system(msp, storey: str, ox: float, oy: float) -> None:
    # 竖向立管：允许（A1 同轴，z 0→8.0）
    T(msp, "JL-1 DN50 A1(0.0)-A1(8.0)", 2.0, 7.0, ox, oy, "GQI-给水", h=205)
    # 水平管段 + 无标高示意文字：系统图误判陷阱，应拦截
    T(msp, "JL-9 DN80 A1(1.0)-B1(1.0)", 6.0, 6.7, ox, oy, "GQI-给水", h=190)
    T(msp, "给水系统示意 JL-99 DN80", 6.0, 8.4, ox, oy, "GQI-给水", h=190)
    # 设备：允许（与平面同点同标高，应被去重）
    T(msp, "AL1 配电箱 800×600×1200 @A1 z=1.4", 2.5, 2.0, ox, oy, "GQI-设备", h=195)


def emit_lighting_plan(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "AL1-WL PC25 A1(1.4)-C1(1.4)", 5.0, 0.45, ox, oy, "GQI-配管", h=175)
    T(msp, "AL1 配电箱 800×600×1200 @A1 z=1.4", 2.5, 2.0, ox, oy, "GQI-设备", h=185)
    T(msp, "RD1 弱电箱 600×400×800 @C1 z=1.5", 11.5, 1.0, ox, oy, "GQI-设备", h=175)


def emit_power_system(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "AL1-WL PC25 A1(1.4)-A1(7.8)", 2.5, 4.5, ox, oy, "GQI-配管", h=185)
    T(msp, "AL1-TR 300×100 A1(3.0)-B1(3.0)", 5.0, 4.2, ox, oy, "GQI-强电", h=185)
    T(msp, "AL1 配电箱 800×600×1200 @A1 z=1.4", 2.5, 2.0, ox, oy, "GQI-设备", h=185)


def emit_hvac_plan(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KT-F1 800×400 A1(3.0)-C1(3.0)", 6.0, 0.4, ox, oy, "GQI-空调风", h=175)
    T(msp, "PY-1 800×500 A1(3.1)-C1(3.1)", 6.0, 0.8, ox, oy, "GQI-防排烟", h=175)
    T(msp, "KT1 空调机组 2000×1500×1800 @A1 z=0.0", 2.0, 1.6, ox, oy, "GQI-设备", h=175)
    T(msp, "PYF1 排烟风机 1500×1200×1500 @C1 z=0.0", 10.0, 1.4, ox, oy, "GQI-设备", h=175)


def emit_smoke_system(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "PY-2 800×500 A1(3.1)-A1(8.1)", 2.0, 6.0, ox, oy, "GQI-防排烟", h=190)
    T(msp, "PY-3 800×500 A1(3.1)-C1(3.1)", 6.0, 5.7, ox, oy, "GQI-防排烟", h=190)


def make_interior_emitter(idx: int) -> Callable:
    def emit(msp, storey: str, ox: float, oy: float) -> None:
        # 内装子图里混用标准结构/门窗/管道图层，模拟 72 张内装子图中的误判来源
        T(msp, f"KZ90{idx} 500×500 4C25 C8@200(2) @A1", 1.0, 1.0, ox, oy, "GTJ-柱", h=150)
        T(msp, f"Q90{idx} 200 4.2 V:C8@200 H:C8@200 @A1-B1", 3.0, 1.2, ox, oy, "GTJ-墙", h=150)
        T(msp, f"M90{idx} 1000×2100 @A1-A2", 3.0, 2.0, ox, oy, "A-门窗标注", h=150)
        T(msp, f"JL-90{idx} DN50 A1(0.5)-B1(0.5)", 3.0, 2.8, ox, oy, "P-给水管道", h=150)
        # 明确内装图层：应走 ignore 哨兵，不计入模型
        T(msp, f"M89{idx} 900×2100 @A1-A2", 3.0, 3.4, ox, oy, "内装-门窗", h=145)
    return emit


def emit_stair_detail(msp, storey: str, ox: float, oy: float) -> None:
    # 模拟视频“楼梯图里 682 个柱归零”：12 个标准柱图层标注 + 梁/板/楼梯
    for i in range(12):
        g = ["A1", "A2", "B1", "B2", "C1", "C2"][i % 6]
        T(msp, f"KZ80{i + 1} 500×500 4C25 C8@200(2) @{g}", 1.0 + (i % 4), 1.0 + (i // 4), ox, oy, "GTJ-柱", h=145)
    T(msp, "KL801(1) 300×700 C8@100/200(2) 2C25;3C25 @A1-B1", 3.0, 0.5, ox, oy, "GTJ-梁", h=145)
    T(msp, "KL802(1) 300×700 C8@100/200(2) 2C25;3C25 @B1-C1", 9.0, 0.5, ox, oy, "GTJ-梁", h=145)
    T(msp, "LB801 h=120 B:C8@150;T:C8@150 @A1-B1", 3.0, 2.5, ox, oy, "GTJ-板", h=145)
    T(msp, "LB802 h=120 B:C8@150;T:C8@150 @B1-C1", 9.0, 2.5, ox, oy, "GTJ-板", h=145)
    T(msp, "LT9 2600×4800 150 @B1", 7.0, 1.8, ox, oy, "GTJ-楼梯", h=150)


def emit_node_detail(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KZ701 700×700 4C25 C8@100(2) @A1", 1.0, 1.0, ox, oy, "GTJ-柱", h=150)
    T(msp, "KL701(1) 300×700 C8@100/200(2) 2C25;3C25 @A1-B1", 3.0, 0.5, ox, oy, "GTJ-梁", h=150)
    T(msp, "LB701 h=120 B:C8@150 @A1-B1", 3.0, 2.5, ox, oy, "GTJ-板", h=150)


def emit_water_detail(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "JL-8 DN40 A1(0.5)-B1(0.5)", 3.0, 0.5, ox, oy, "P-给水管道", h=150)
    T(msp, "ZJF9 DN50 @A1 z=1.0", 0.5, 1.0, ox, oy, "P-阀门", h=150)
    T(msp, "M9997 1000×2100 @A1-A2", 3.0, 2.0, ox, oy, "A-门窗标注", h=150)


def emit_window_table(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "M8888 1200×2100 @A1-A2", 3.0, 1.0, ox, oy, "A-门窗标注", h=150)
    T(msp, "C8888 1800×1800 @A1-A2", 3.0, 2.0, ox, oy, "A-门窗标注", h=150)


SHEETS: List[Tuple[str, str, str, str, str, Callable]] = [
    # 土建正例
    ("结施-00", "结构设计总说明", "结构", "S-说明", "F1", emit_notes),
    ("建施-01", "一层平面图", "建筑", "A-墙体标注", "F1", emit_arch_f1),
    ("结施-01", "一层柱平法施工图", "结构", "S-柱平法标注", "F1", emit_cols_f1),
    ("结施-02", "一层墙柱平法施工图", "结构", "GTJ-墙柱", "F1", emit_wall_col_f1),
    ("结施-03", "一层梁平法施工图", "结构", "S-梁集中标注", "F1", emit_beams_f1),
    ("结施-04", "一层板平法施工图", "结构", "S-板平法标注", "F1", emit_slabs_f1),
    ("结施-05", "二层柱平法施工图", "结构", "S-柱平法标注", "F2", emit_cols_f2),
    ("结施-06", "二层梁平法施工图", "结构", "S-梁集中标注", "F2", emit_beams_f2),
    ("结施-07", "二层板平法施工图", "结构", "S-板平法标注", "F2", emit_slabs_f2),
    ("结施-08", "基础平面布置图", "结构", "S-基础标注", "BASE", emit_foundation),
    # 安装正例 + 系统图限制
    ("水施-01", "一层给排水平面图", "给排水", "P-给水管道", "F1", emit_water_plan),
    ("水施-02", "一层给水系统图", "给排水", "GQI-给水", "F1", emit_water_system),
    ("电施-01", "一层照明平面图", "电气", "GQI-配管", "F1", emit_lighting_plan),
    ("电施-02", "一层强电配电系统图", "电气", "GQI-强电", "F1", emit_power_system),
    ("暖施-01", "一层通风平面图", "暖通", "GQI-空调风", "F1", emit_hvac_plan),
    ("暖施-02", "一层排烟系统图", "暖通", "GQI-防排烟", "F1", emit_smoke_system),
    # 内装子图陷阱（6 张）
    ("装施-01", "一层内装平面图", "建筑", "内装-门窗", "F1", make_interior_emitter(1)),
    ("装施-02", "一层天花布置图", "建筑", "内装-门窗", "F1", make_interior_emitter(2)),
    ("装施-03", "一层地面铺装图", "建筑", "内装-门窗", "F1", make_interior_emitter(3)),
    ("装施-04", "一层家具布置图", "建筑", "内装-门窗", "F1", make_interior_emitter(4)),
    ("装施-05", "一层内装A立面图", "建筑", "内装-门窗", "F1", make_interior_emitter(5)),
    ("装施-06", "一层内装B立面图", "建筑", "内装-门窗", "F1", make_interior_emitter(6)),
    # 详图/说明/表格陷阱
    ("结施-09", "二层楼梯结构详图", "结构", "GTJ-柱", "F2", emit_stair_detail),
    ("结施-10", "一层梁柱节点详图", "结构", "GTJ-柱", "F1", emit_node_detail),
    ("水施-03", "一层卫生间给水大样图", "给排水", "P-给水管道", "F1", emit_water_detail),
    ("建施-02", "一层门窗表", "建筑", "A-门窗标注", "F1", emit_window_table),
]

LAYERS = ["图框", "图签", "图名", "轴网", "S-轴网", "S-说明", "S-楼层表",
          "A-墙体标注", "A-门窗标注", "GTJ-楼梯", "GTJ-墙柱", "GTJ-柱", "GTJ-墙", "GTJ-梁", "GTJ-板",
          "S-柱平法标注", "S-梁集中标注", "S-梁原位标注", "S-板平法标注", "S-基础标注", "S-基础梁标注",
          "P-给水管道", "P-排水管道", "P-阀门", "GQI-给水", "GQI-排水", "GQI-配管", "GQI-强电",
          "GQI-空调风", "GQI-防排烟", "GQI-设备", "0", "平法标注", "内装-门窗"]


def build_scope_guard_building(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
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
    ap = argparse.ArgumentParser(description="生成图纸范围门控/误判拦截验证图纸（26 张）")
    ap.add_argument("--out", default="/tmp/scope_guard_building.dxf")
    args = ap.parse_args()
    p = build_scope_guard_building(Path(args.out))
    print(f"已生成 {len(SHEETS)} 张范围门控验证图纸：{p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())