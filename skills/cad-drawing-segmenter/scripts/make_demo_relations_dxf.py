#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_demo_relations_dxf.py — 生成“跨图关联 + 剖面↔配筋一致性核对”演示 DXF（10 张图）

演示内容：
  01 一层平面图           建施-03  出现剖切索引 1-1 / 2-2、引用“详见建施-20”、提到“卫生间大样”
  02 一层梁配筋图         结施-05  KL1(2) 300×600 / Φ8@100/200(2) / 2Φ25;4Φ25、WKL2(3) 250×500 …
  03 一层1-1剖面图        结施-06  KL1、WKL2 与配筋图一致 → 预期“✅ 一致”
  04 一层2-2剖面图        结施-07  KL1 下部纵筋写成 5Φ22（配筋图为 4Φ25）→ 预期“❌ 不一致”
  05 给水系统图           水施-01  WL-1 / WL-2 / PL-1
  06 一层给排水平面图     水施-04  WL-1 / WL-2 / PL-1 → 与系统图按共同编号关联
  07 配电系统图           电施-01  AL1 / AL2 / AP1
  08 一层照明平面图       电施-05  AL1 / AL2 → 与系统图按共同编号关联
  09 一层卫生间大样图     建施-20  被一层平面图“详见建施-20”引用；关键词“卫生间”命中一层平面图/给排水平面图
  10 一层楼梯大样图       建施-21  关键词“楼梯”命中一层平面图“楼梯间”

用法：
  python make_demo_relations_dxf.py --out demo_relations.dxf
  python cad_segmenter.py --input demo_relations.dxf --out demo_rel_out
"""
from __future__ import annotations

import argparse
from pathlib import Path

import ezdxf

from make_demo_dxf import W, H, GAP, add_sheet

SPECS = [
    dict(
        title="一层平面图", no="建施-03", discipline="建筑", layer="建筑-墙体", note="1:100",
        texts=["±0.000", "客厅", "卧室", "厨房", "楼梯间", "M1021", "C1518",
               "1-1", "2-2", "详见建施-20", "卫生间大样", "指北针"],
    ),
    dict(
        title="一层梁配筋图", no="结施-05", discipline="结构", layer="梁平法标注", note="1:100",
        texts=["KL1(2) 300×600", "Φ8@100/200(2)", "2Φ25;4Φ25", "G4Φ12",
               "WKL2(3) 250×500", "Φ8@100(2)", "2Φ20;3Φ20", "N2Φ16", "1-1", "2-2"],
        positions={"KL1(2) 300×600": (7000, 30000), "Φ8@100/200(2)": (7000, 28000),
                   "2Φ25;4Φ25": (7000, 26000), "G4Φ12": (7000, 24000),
                   "WKL2(3) 250×500": (25000, 30000), "Φ8@100(2)": (25000, 28000),
                   "2Φ20;3Φ20": (25000, 26000), "N2Φ16": (25000, 24000),
                   "1-1": (45000, 30000), "2-2": (45000, 26000)},
    ),
    dict(
        title="一层1-1剖面图", no="结施-06", discipline="结构", layer="剖面标注", note="1:50",
        texts=["KL1(2) 300×600", "Φ8@100/200(2)", "上部纵筋 2Φ25", "下部纵筋 4Φ25", "G4Φ12",
               "WKL2(3) 250×500", "Φ8@100(2)", "上部纵筋 2Φ20", "下部纵筋 3Φ20", "N2Φ16"],
        positions={"KL1(2) 300×600": (7000, 30000), "Φ8@100/200(2)": (7000, 28000),
                   "上部纵筋 2Φ25": (7000, 26000), "下部纵筋 4Φ25": (7000, 24000),
                   "G4Φ12": (7000, 22000),
                   "WKL2(3) 250×500": (25000, 30000), "Φ8@100(2)": (25000, 28000),
                   "上部纵筋 2Φ20": (25000, 26000), "下部纵筋 3Φ20": (25000, 24000),
                   "N2Φ16": (25000, 22000)},
    ),
    dict(
        title="一层2-2剖面图", no="结施-07", discipline="结构", layer="剖面标注", note="1:50",
        texts=["KL1(2) 300×600", "Φ8@100/200(2)", "上部纵筋 2Φ25", "下部纵筋 5Φ22", "G4Φ12"],
        positions={"KL1(2) 300×600": (7000, 30000), "Φ8@100/200(2)": (7000, 28000),
                   "上部纵筋 2Φ25": (7000, 26000), "下部纵筋 5Φ22": (7000, 24000),
                   "G4Φ12": (7000, 22000)},
    ),
    dict(
        title="给水系统图", no="水施-01", discipline="给排水", layer="给水系统", note="—",
        texts=["WL-1", "WL-2", "PL-1", "JL-1", "水表", "阀门"],
    ),
    dict(
        title="一层给排水平面图", no="水施-04", discipline="给排水", layer="给水平面", note="1:100",
        texts=["WL-1", "WL-2", "PL-1", "水表", "卫生间", "给水管道"],
    ),
    dict(
        title="配电系统图", no="电施-01", discipline="电气", layer="配电系统", note="—",
        texts=["AL1", "AL2", "AP1", "配电箱", "断路器"],
    ),
    dict(
        title="一层照明平面图", no="电施-05", discipline="电气", layer="电气管线", note="1:100",
        texts=["AL1", "AL2", "照明灯具", "开关", "管线"],
    ),
    dict(
        title="一层卫生间大样图", no="建施-20", discipline="建筑", layer="大样标注", note="1:50",
        texts=["卫生间", "详图", "M0821", "地漏"],
    ),
    dict(
        title="一层楼梯大样图", no="建施-21", discipline="建筑", layer="大样标注", note="1:50",
        texts=["楼梯", "LT1", "踏步", "栏杆"],
    ),
]

LAYERS = [("图框", 7), ("图签", 3), ("图名", 2), ("轴网", 1), ("建筑-墙体", 8),
          ("梁平法标注", 4), ("剖面标注", 1), ("给水系统", 5), ("给水平面", 5),
          ("配电系统", 6), ("电气管线", 6), ("大样标注", 3)]


def build_relations_demo(path: Path, cols: int = 4) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    for name, color in LAYERS:
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    msp = doc.modelspace()
    for i, spec in enumerate(SPECS):
        row, col = divmod(i, cols)
        origin = (col * (W + GAP), -row * (H + GAP))
        add_sheet(msp, doc, origin, spec)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(path))
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="生成跨图关联演示 DXF（10 张图）")
    ap.add_argument("--out", "-o", default="demo_relations.dxf")
    args = ap.parse_args()
    p = build_relations_demo(Path(args.out))
    print(f"已生成关联演示 DXF: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())