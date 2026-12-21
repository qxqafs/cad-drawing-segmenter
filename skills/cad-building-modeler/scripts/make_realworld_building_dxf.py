#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_realworld_building_dxf.py — B 站施工图习惯“脏数据”验证图纸（v2.7.0）

模拟真实设计院/广联达 CAD 识别痛点（不照搬任何受版权保护图纸，全部程序合成）：
  1. 非标准中文图层：S-柱平法标注 / S-梁集中标注 / S-梁原位标注 / A-门窗标注 / P-给水管道；
  2. 多行梁平法集中标注：首行 `KL1(2A) 300×700`，下方分行箍筋/纵筋/侧面筋；
  3. 标注不带 @A1-B2：按标注坐标就近推断轴网交点、梁墙轴线、板所在柱网格；
  4. 全角字符、`*`/`x` 乘号、`%%132` 钢筋符号、`KL(2A)` 悬挑跨号；
  5. 暗柱代号 GHJ/YBZ、端柱 DZ；梁原位标注单独图层；
  6. 结构总说明中的楼层表（BASE/1F/2F/RF）决定标高与层高；
  7. 门窗按最近墙推断宿主；给排水无轴号管段按最近轴线推断。

用法：python3 make_realworld_building_dxf.py --out /tmp/realworld_building.dxf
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
if str(SEG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SEG_SCRIPTS))
from make_demo_dxf import GAP, H, W, add_sheet  # noqa: E402

GRID_X = {"A": 0.0, "B": 6.0, "C": 12.0}
GRID_Y = {"1": 0.0, "2": 5.0}
G = {f"{a}{n}": (x, y) for a, x in GRID_X.items() for n, y in GRID_Y.items()}
LOCAL_ORIGIN = (8000.0, 10000.0)


def L(x: float, y: float, ox: float, oy: float) -> Tuple[float, float]:
    return (ox + LOCAL_ORIGIN[0] + x * 1000.0, oy + LOCAL_ORIGIN[1] + y * 1000.0)


def T(msp, text: str, x: float, y: float, ox: float, oy: float, layer: str,
      h: float = 220.0, align=TextEntityAlignment.MIDDLE_CENTER) -> None:
    t = msp.add_text(text, height=h, dxfattribs={"layer": layer})
    t.set_placement(L(x, y, ox, oy), align=align)


def draw_grid(msp, ox: float, oy: float) -> None:
    for _a, x in GRID_X.items():
        msp.add_line(L(x, -1.0, ox, oy), L(x, 6.0, ox, oy), dxfattribs={"layer": "S-轴网"})
    for _n, y in GRID_Y.items():
        msp.add_line(L(-1.0, y, ox, oy), L(13.0, y, ox, oy), dxfattribs={"layer": "S-轴网"})
    for label, (x, y) in G.items():
        T(msp, label, x, y, ox, oy, "S-轴网", h=170)


def emit_notes(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "结构设计总说明（合成验证图）", 6.0, 4.3, ox, oy, "S-说明", h=260)
    T(msp, "楼层表", 6.0, 3.6, ox, oy, "S-楼层表", h=240)
    for i, row in enumerate(["BASE -1.800 1.800", "1F 0.000 4.500", "2F 4.500 3.600", "RF 8.100 3.000"]):
        T(msp, row, 6.0, 3.2 - i * 0.35, ox, oy, "S-楼层表", h=180)


def emit_arch(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "MQ1 200 4.5", 3.0, 0.3, ox, oy, "A-墙体标注", h=160)
    T(msp, "MQ2 200 4.5", 3.0, 5.3, ox, oy, "A-墙体标注", h=160)
    T(msp, "Q1 200 4.5 V:C8@200 H:C8@200", 0.3, 2.5, ox, oy, "A-墙体标注", h=160)
    T(msp, "M1021 1000×2100", 3.0, 0.12, ox, oy, "A-门窗标注", h=150)
    T(msp, "C1518 1500×1800", 1.5, 0.12, ox, oy, "A-门窗标注", h=150)


def emit_cols_f1(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "KZ1 500×500 4%%13225 %%1328@100/200(2)", 6.1, 0.55, ox, oy, "S-柱平法标注", h=160)
    T(msp, "ＫＺ２ ６００＊６００ 4%%13225 %%1328@100/200(2)", 11.9, 0.6, ox, oy, "S-柱平法标注", h=160)
    T(msp, "GHJ1 400×400 6%%13220 %%1328@100(2)", 0.45, 0.45, ox, oy, "S-柱平法标注", h=160)
    T(msp, "YBZ2 300×400 4C20 C8@200(2)", 11.55, 4.45, ox, oy, "S-柱平法标注", h=160)
    T(msp, "DZ1 500×600 6C22 C8@100/200(2)", 5.55, 5.45, ox, oy, "S-柱平法标注", h=160)


def emit_cols_f2(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "GZ1 300×300 4C14 C6@100/200(2)", 0.3, 4.65, ox, oy, "S-柱平法标注", h=160)
    T(msp, "GHJ3 300×400 4C18 C6@200(2)", 6.2, 0.3, ox, oy, "S-柱平法标注", h=160)


def emit_beams_f1(msp, storey: str, ox: float, oy: float) -> None:
    # 多行集中标注（无 @轴号）→ 按坐标就近匹配 A1-B1 梁段
    T(msp, "KL1(2A) 300×700", 1.8, 0.55, ox, oy, "S-梁集中标注", h=155)
    T(msp, "%%1328@100/200(2)", 1.8, 0.85, ox, oy, "S-梁集中标注", h=155)
    T(msp, "2%%13225;3%%13225", 1.8, 1.15, ox, oy, "S-梁集中标注", h=155)
    T(msp, "G4%%13212", 1.8, 1.45, ox, oy, "S-梁集中标注", h=155)
    # 单行无轴号（竖向 B1-B2）
    T(msp, "KL2(1) 300×700 C8@100/200(2) 2C25;3C25", 6.3, 2.5, ox, oy, "S-梁集中标注", h=155)
    # 有轴号 + 星号乘号
    T(msp, "L1(1) 250*500 C6@200(2) 2C20;2C20 @A2-B2", 3.0, 5.32, ox, oy, "S-梁集中标注", h=155)
    # 原位标注（单独图层，靠近 KL1）
    T(msp, "4C25", 0.7, 0.22, ox, oy, "S-梁原位标注", h=150)
    T(msp, "2C22", 6.2, 1.5, ox, oy, "S-梁原位标注", h=150)


def emit_beams_f2(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "L1(1) 250×550 C6@200(2) 2C20;2C20", 3.0, 5.3, ox, oy, "S-梁集中标注", h=155)


def emit_beams_rf(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "WKL1(2) 300*650 C8@100/200(2) 2C25;4C25 @B1-C1", 9.0, 0.35, ox, oy, "S-梁集中标注", h=155)


def emit_slabs_f1(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "LB1 h=120 B:C8@150;T:C8@150", 3.0, 2.5, ox, oy, "S-板平法标注", h=170)
    T(msp, "XB1 h=100", 9.0, 2.5, ox, oy, "S-板平法标注", h=170)


def emit_slabs_rf(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "WB1 h=120 B:C8@150;T:C8@150", 3.0, 2.5, ox, oy, "S-板平法标注", h=170)


def emit_foundation(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "DJ01 2400×2400×600 C12@150", 0.35, 0.35, ox, oy, "S-基础标注", h=160)
    T(msp, "CT1 3000×3000×1000 C14@150", 11.55, 4.55, ox, oy, "S-基础标注", h=160)
    T(msp, "ZH1 D600 L12000", 5.8, 4.4, ox, oy, "S-基础标注", h=160)
    # 多行基础梁集中标注，竖向 B1-B2
    T(msp, "JCL1(1) 300×700", 5.55, 2.0, ox, oy, "S-基础梁标注", h=155)
    T(msp, "C8@100/200(2)", 5.55, 2.3, ox, oy, "S-基础梁标注", h=155)
    T(msp, "2C25;3C25", 5.55, 2.6, ox, oy, "S-基础梁标注", h=155)


def emit_water(msp, storey: str, ox: float, oy: float) -> None:
    T(msp, "JL-1 DN50", 3.0, 0.28, ox, oy, "P-给水管道", h=160)
    T(msp, "WL-1 DN100", 0.28, 2.5, ox, oy, "P-排水管道", h=160)


SHEETS: List[Tuple[str, str, str, str, str, Callable]] = [
    ("结施-00", "结构设计总说明", "结构", "S-说明", "F1", emit_notes),
    ("建施-01", "一层平面图", "建筑", "A-墙体标注", "F1", emit_arch),
    ("结施-02", "一层柱平法施工图", "结构", "S-柱平法标注", "F1", emit_cols_f1),
    ("结施-03", "一层梁平法施工图", "结构", "S-梁集中标注", "F1", emit_beams_f1),
    ("结施-04", "一层板平法施工图", "结构", "S-板平法标注", "F1", emit_slabs_f1),
    ("结施-05", "二层柱平法施工图", "结构", "S-柱平法标注", "F2", emit_cols_f2),
    ("结施-06", "二层梁平法施工图", "结构", "S-梁集中标注", "F2", emit_beams_f2),
    ("结施-07", "屋面层梁平法施工图", "结构", "S-梁集中标注", "RF", emit_beams_rf),
    ("结施-08", "屋面层板平法施工图", "结构", "S-板平法标注", "RF", emit_slabs_rf),
    ("结施-09", "基础平面布置图", "结构", "S-基础标注", "BASE", emit_foundation),
    ("水施-01", "一层给排水平面图", "给排水", "P-给水管道", "F1", emit_water),
]

LAYERS = ["图框", "图签", "图名", "轴网", "S-轴网", "S-说明", "S-楼层表", "A-墙体标注", "A-门窗标注",
          "S-柱平法标注", "S-梁集中标注", "S-梁原位标注", "S-板平法标注", "S-基础标注",
          "S-基础梁标注", "P-给水管道", "P-排水管道"]


def build_realworld_building(path: Path) -> Path:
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
    ap = argparse.ArgumentParser(description="生成 B 站施工图习惯“脏数据”验证图纸（11 张）")
    ap.add_argument("--out", default="/tmp/realworld_building.dxf")
    args = ap.parse_args()
    p = build_realworld_building(Path(args.out))
    print(f"已生成 {len(SHEETS)} 张真实施工图风格验证图纸：{p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())