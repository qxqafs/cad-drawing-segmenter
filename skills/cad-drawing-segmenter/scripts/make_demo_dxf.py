#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_demo_dxf.py — 生成演示用“整套结构/建筑 CAD 图纸”DXF（7 张图）

演示内容（全部放在一个模型空间里，和设计院常见出图习惯一致）：
  01 一层平面图（建筑）       建施-03   1:100   客厅/卧室/门窗/±0.000
  02 一层梁配筋图（结构）     结施-05   KL1(2) 300×600 / Φ8@100/200(2)
  03 二层板配筋图（结构）     结施-12   LB1 h=120 / 支座负筋 Φ8@200
  04 二层柱平法施工图（结构） 结施-08   KZ1 400×400 / 4Φ25
  05 结构设计总说明（结构）   结施-01   通用
  06 屋面梁板配筋图（结构）   结施-15   使用“A1图框”块 + ATTRIB 图签
  07 地下一层墙柱平法施工图   结施-03   YBZ1 / Q1

用法：
  python make_demo_dxf.py --out demo_project.dxf
  python make_demo_dxf.py --out demo_no_frames.dxf --no-frames
"""
from __future__ import annotations

import argparse
from pathlib import Path

import ezdxf


SPECS = [
    dict(
        title="一层平面图", no="建施-03", discipline="建筑", layer="建筑-墙体",
        texts=["±0.000", "客厅", "卧室", "厨房", "楼梯间", "M1021", "C1518", "散水", "指北针"],
        note="1:100",
    ),
    dict(
        title="一层梁配筋图", no="结施-05", discipline="结构", layer="梁平法标注",
        texts=["KL1(2) 300×600", "Φ8@100/200(2)", "2Φ25;4Φ25", "WKL2(3) 250×500", "G4Φ12", "N2Φ16"],
        note="1:100",
    ),
    dict(
        title="二层板配筋图", no="结施-12", discipline="结构", layer="板钢筋",
        texts=["LB1 h=120", "B X Y Φ8@150", "支座负筋 Φ8@200", "分布筋 Φ6@200", "温度筋 Φ6@150"],
        note="1:100",
    ),
    dict(
        title="二层柱平法施工图", no="结施-08", discipline="结构", layer="柱配筋",
        texts=["KZ1 400×400", "4Φ25", "Φ8@100/200", "KZ2 500×500", "12Φ25"],
        note="1:100",
    ),
    dict(
        title="结构设计总说明", no="结施-01", discipline="结构", layer="结构说明",
        texts=["混凝土强度等级 C30", "钢筋保护层厚度 20mm", "抗震等级 三级", "结构设计总说明"],
        note="—",
    ),
    dict(
        title="屋面梁板配筋图", no="结施-15", discipline="结构", layer="屋面配筋",
        texts=["WKL3(2) 250×600", "Φ8@100(2)", "WB1 h=120 B X Y Φ8@150", "3Φ20;3Φ22"],
        note="1:100", block_frame=True,
    ),
    dict(
        title="地下一层墙柱平法施工图", no="结施-03", discipline="结构", layer="墙柱配筋",
        texts=["YBZ1 200×400", "Q1 200厚", "Φ8@200", "GBZ2 300×400", "4Φ20"],
        note="1:100",
    ),
]

W, H = 60000.0, 40000.0
GAP = 8000.0


def _local(origin, x, y):
    return (origin[0] + x, origin[1] + y)


def add_sheet(msp, doc, origin, spec, block_frame=False):
    ox, oy = origin
    layer = spec["layer"]

    if block_frame:
        bname = "A1图框"
        if bname not in doc.blocks:
            blk = doc.blocks.new(bname)
            blk.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": "图框"})
            blk.add_line((0, 0), (W, H), dxfattribs={"layer": "图框"})
            blk.add_line((0, H), (W, 0), dxfattribs={"layer": "图框"})
            for tag, y in (("图名", 5600), ("图号", 4200), ("专业", 2800), ("比例", 1400)):
                blk.add_attdef(tag, insert=(44000, y), dxfattribs={"height": 700, "layer": "图签"})
        ins = msp.add_blockref(bname, origin, dxfattribs={"layer": "图框"})
        ins.add_attrib("图名", spec["title"], insert=_local(origin, 45500, 5600), dxfattribs={"height": 700, "layer": "图签"})
        ins.add_attrib("图号", spec["no"], insert=_local(origin, 45500, 4200), dxfattribs={"height": 700, "layer": "图签"})
        ins.add_attrib("专业", spec["discipline"], insert=_local(origin, 45500, 2800), dxfattribs={"height": 700, "layer": "图签"})
        ins.add_attrib("比例", spec["note"], insert=_local(origin, 45500, 1400), dxfattribs={"height": 700, "layer": "图签"})
    else:
        msp.add_lwpolyline([_local(origin, 0, 0), _local(origin, W, 0), _local(origin, W, H), _local(origin, 0, H)],
                           close=True, dxfattribs={"layer": "图框"})
        # 图签栏
        msp.add_lwpolyline([_local(origin, 43000, 800), _local(origin, 43000, 6500),
                            _local(origin, 59500, 6500), _local(origin, 59500, 800)],
                           close=True, dxfattribs={"layer": "图签"})
        for i, (txt, y) in enumerate([(f"图名：{spec['title']}", 5600), (f"图号：{spec['no']}", 4200),
                                       (f"专业：{spec['discipline']}", 2800), (f"比例：{spec['note']}", 1400)]):
            msp.add_text(txt, height=650, dxfattribs={"layer": "图签"}).set_placement(_local(origin, 43500, y))

    # 轴线网（模拟图纸内容，方便观察图框归属）
    for i in range(6):
        x = 5000 + i * 6500
        msp.add_line(_local(origin, x, 10000), _local(origin, x, 33000), dxfattribs={"layer": "轴网"})
    for j in range(5):
        y = 10000 + j * 5500
        msp.add_line(_local(origin, 5000, y), _local(origin, 40000, y), dxfattribs={"layer": "轴网"})

    # 图名（大字，居中下方）
    msp.add_text(spec["title"], height=1300, dxfattribs={"layer": "图名"}).set_placement(_local(origin, 8000, 3500))

    # 专业注释文字（可用 positions 指定空间位置，模拟真实标注块）
    positions = spec.get("positions") or {}
    for k, t in enumerate(spec["texts"]):
        if t in positions:
            px, py = positions[t]
        else:
            px, py = 7000 + (k % 3) * 11000, 29000 - (k // 3) * 4500
        msp.add_text(t, height=500, dxfattribs={"layer": layer}).set_placement(_local(origin, px, py))


def build_demo(path: Path, frames: bool = True) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    for name, color in [("图框", 7), ("图签", 3), ("图名", 2), ("轴网", 1),
                        ("建筑-墙体", 8), ("梁平法标注", 4), ("板钢筋", 5), ("柱配筋", 6),
                        ("结构说明", 7), ("屋面配筋", 4), ("墙柱配筋", 6)]:
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    msp = doc.modelspace()

    for i, spec in enumerate(SPECS):
        row, col = divmod(i, 3)
        origin = (col * (W + GAP), -row * (H + GAP))
        if frames:
            add_sheet(msp, doc, origin, spec, block_frame=spec.get("block_frame", False))
        else:
            # 无图框模式：用稀疏的内容线 + 标题文字模拟“无图框图”
            ox, oy = origin
            layer = spec["layer"]
            for k in range(4):
                msp.add_line((ox + 8000, oy + 10000 + k * 6000), (ox + 42000, oy + 10000 + k * 6000),
                             dxfattribs={"layer": layer})
                msp.add_line((ox + 8000 + k * 8000, oy + 10000), (ox + 8000 + k * 8000, oy + 30000),
                             dxfattribs={"layer": layer})
            msp.add_text(spec["title"], height=1300, dxfattribs={"layer": "图名"}).set_placement((ox + 8000, oy + 3500))
            for k, t in enumerate(spec["texts"]):
                msp.add_text(t, height=500, dxfattribs={"layer": layer}).set_placement(
                    (ox + 8000, oy + 27000 - k * 3000)
                )

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(path))
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", "-o", default="demo_project.dxf")
    ap.add_argument("--no-frames", action="store_true", help="不画图框，用于测试空白网格聚类兜底")
    args = ap.parse_args()
    p = build_demo(Path(args.out), frames=not args.no_frames)
    print(f"已生成演示 DXF: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())