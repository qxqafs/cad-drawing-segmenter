#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_stress_dxf.py — 生成“复杂整套图纸”压力测试 DXF（1#/2# 两栋楼、38 张图）

用来检验插件在更接近真实项目的图纸集上的表现，覆盖：
  - 两栋楼复用同一批图号（建施-03 / 建施-20 / 结施-06 / 水施-04 / 电施-05），检验楼号隔离
  - 三栋楼层（一层/二层/三层/屋面）各自出现 1-1、2-2 剖切索引，检验同层优先
  - 梁平法标注拆成多行 TEXT，且创建顺序打乱，只能靠空间位置归属到各自梁编号
  - 剖面图纵筋上下位置靠图面 y 坐标判断，同样打乱创建顺序
  - 侧面筋 G/N 类型差异、箍筋肢数差异、下部纵筋差异、剖面出现配筋图没有的梁
  - 系统图与多楼层平面图共享立管/回路编号（给水+排水共享 WL；照明/动力/屋面共享 AL/AP）
  - 大样图索引（大样B、节点①）、关键词（楼梯/卫生间/女儿墙）、图号引用（建施-99 缺失）
  - 建筑说明/结构说明、板配筋、柱平法、基础平面、楼梯结构详图、暖通系统图

用法：
  python make_stress_dxf.py --out complex_project.dxf
  python cad_segmenter.py --input complex_project.dxf --out complex_out
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import ezdxf

from make_demo_dxf import W, H, GAP

LAYERS = [("图框", 7), ("图签", 3), ("图名", 2), ("轴网", 1), ("建筑-墙体", 8),
          ("梁平法标注", 4), ("剖面标注", 1), ("板钢筋", 5), ("柱配筋", 6),
          ("给水系统", 5), ("给水平面", 5), ("配电系统", 6), ("电气管线", 6),
          ("大样标注", 3), ("暖通", 4), ("基础", 2), ("结构说明", 7)]


def _beam_plan_block(col, row, beam):
    """一根梁的集中标注，拆成 4 行放在同一空间块内（返回 [(text,x,y),…]）。"""
    x = 4500 + col * 12500
    y = 31500 - row * 11500
    lines = [beam["label"], beam["stirrup"], beam["long"], beam.get("side", "")]
    return [(t, x, y - k * 1500) for k, t in enumerate(lines) if t]


def _beam_section_block(col, row, beam):
    """剖面图里一根梁的标注：上部筋文字在上、下部筋文字在下（靠 y 区分）。"""
    x = 4500 + col * 12500
    y = 30000 - row * 11500
    out = [(beam["label"], x, y)]
    if beam.get("dim"):
        out.append((beam["dim"], x, y - 1300))
    if beam.get("stirrup"):
        out.append((beam["stirrup"], x, y - 2400))
    if beam.get("top"):
        out.append((beam["top"], x, y - 3600))       # 图面较高 → 上部
    if beam.get("bottom"):
        out.append((beam["bottom"], x, y - 5000))    # 图面较低 → 下部
    if beam.get("side"):
        out.append((beam["side"], x, y - 6100))
    return out


def _mk_beams(beams):
    return [dict(b) for b in beams]


SPECS = []

def add(title, no, discipline, floor_hint=None, texts=None, kind="plain", blocks=None, block_frame=False):
    SPECS.append(dict(title=title, no=no, discipline=discipline, texts=texts or [],
                      kind=kind, blocks=blocks or [], block_frame=block_frame))


# ============================ 1#楼：建筑 ============================
add("1#楼建筑设计总说明", "建施-01", "建筑", texts=["1#楼", "墙体材料", "门窗表", "防火分区", "设计说明"])
add("1#楼一层平面图", "建施-03", "建筑", texts=[
    "±0.000", "客厅", "卧室", "厨房", "楼梯间", "卫生间", "1-1", "2-2", "3-3", "A-A",
    "详见建施-20", "详见大样B", "详见建施-99", "指北针"])
add("1#楼二层平面图", "建施-04", "建筑", texts=[
    "3.600", "客厅", "卧室", "楼梯间", "卫生间", "1-1", "2-2", "详见建施-21"])
add("1#楼三层平面图", "建施-05", "建筑", texts=[
    "7.200", "客厅", "卧室", "楼梯间", "卫生间", "1-1", "2-2", "详见建施-22"])
add("1#楼屋面平面图", "建施-06", "建筑", texts=[
    "屋面排水", "女儿墙", "雨水斗", "1-1", "详见节点①", "屋面层"])
add("1#楼一层卫生间大样图", "建施-20", "建筑", kind="detail",
    texts=["卫生间", "大样B", "M0821", "地漏", "1:50"])
add("1#楼二层楼梯大样图", "建施-21", "建筑", kind="detail",
    texts=["楼梯", "LT1", "踏步", "栏杆", "1:50"])
add("1#楼屋面女儿墙大样图", "建施-22", "建筑", kind="detail",
    texts=["女儿墙", "屋面", "压顶", "1:20"])
add("1#楼节点①女儿墙大样图", "建施-23", "建筑", kind="detail",
    texts=["节点①", "女儿墙", "泛水", "1:20"])

# ============================ 1#楼：结构 ============================
add("1#楼结构设计总说明", "结施-01", "结构", texts=[
    "1#楼", "混凝土强度等级 C30", "钢筋保护层厚度 20mm", "抗震等级 三级", "结构设计总说明"])
add("1#楼基础平面布置图", "结施-02", "结构", texts=["独立基础 J1", "J1 2500×2500", "基础底标高 -1.500"])
add("1#楼一层柱平法施工图", "结施-03", "结构", texts=["KZ1 400×400", "4Φ25", "Φ8@100/200", "KZ2 500×500", "12Φ25"])

add("1#楼一层梁配筋图", "结施-04", "结构", kind="beam_plan", texts=["1-1", "2-2", "A-A"], blocks=_mk_beams([
    dict(label="KL1(2) 300×700", stirrup="C10@100/200(4)", long="2C25+(2C12);4C25", side="G4C12"),
    dict(label="KL2(3) 300×700", stirrup="Φ8@100/200(2)", long="2Φ25;4Φ25", side="N4Φ12"),
    dict(label="WKL1(2) 250×600", stirrup="Φ8@100/200(2)", long="2Φ22;3Φ22", side="G2Φ12"),
    dict(label="L3(1) 200×400", stirrup="Φ6@200(2)", long="2Φ14;2Φ16", side=""),
]))
add("1#楼一层板配筋图", "结施-05", "结构", texts=[
    "LB1 h=120", "B X Y Φ8@150", "支座负筋 Φ8@200", "分布筋 Φ6@200", "温度筋 Φ6@150"])
add("1#楼一层1-1剖面图", "结施-06", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL1(2)", dim="300×700", stirrup="Φ10@100/200(4)", top="上部纵筋 2Φ25", bottom="下部纵筋 4Φ25", side="G4Φ12"),
]))
add("1#楼一层2-2剖面图", "结施-07", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL1(2)", dim="300×700", stirrup="Φ10@100/200(4)", top="上部纵筋 2Φ25", bottom="下部纵筋 5Φ22", side="G4Φ12"),
]))
add("1#楼一层A-A剖面图", "结施-08", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL2(3)", dim="300×700", stirrup="Φ8@100/200(2)", top="上部纵筋 2Φ25", bottom="下部纵筋 4Φ25", side="G4Φ12"),
    dict(label="WKL1(2)", dim="250×600", stirrup="Φ8@100/200(4)", top="上部纵筋 2Φ22", bottom="下部纵筋 3Φ22", side="G2Φ12"),
    dict(label="L4(1)", dim="200×400", stirrup="Φ6@200(2)", top="上部纵筋 2Φ14", bottom="下部纵筋 2Φ16", side=""),
]))

add("1#楼二层梁配筋图", "结施-09", "结构", kind="beam_plan", texts=["1-1", "2-2"], blocks=_mk_beams([
    dict(label="KL1(2) 300×600", stirrup="Φ8@100/200(2)", long="2Φ22;4Φ22", side="G4Φ12"),
    dict(label="KL2(3) 300×700", stirrup="Φ8@100/200(2)", long="2Φ25;4Φ25", side="G4Φ12"),
    dict(label="WKL1(2) 250×550", stirrup="Φ8@100(2)", long="2Φ20;3Φ20", side="G2Φ12"),
]))
add("1#楼二层板配筋图", "结施-10", "结构", texts=["LB2 h=120", "B X Y Φ8@150", "支座负筋 Φ8@180"])
add("1#楼二层1-1剖面图", "结施-11", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL1(2)", dim="300×600", stirrup="Φ8@100/200(2)", top="上部纵筋 2Φ22", bottom="下部纵筋 4Φ22", side="G4Φ12"),
]))
add("1#楼二层2-2剖面图", "结施-12", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL2(3)", dim="300×700", stirrup="Φ8@100/200(2)", top="上部纵筋 2Φ25", bottom="下部纵筋 4Φ25", side="G4Φ12"),
]))

add("1#楼三层梁配筋图", "结施-13", "结构", kind="beam_plan", texts=["1-1"], block_frame=True, blocks=_mk_beams([
    dict(label="KL1(2) 300×600", stirrup="Φ8@100/200(2)", long="2Φ22;4Φ22", side="G4Φ12"),
    dict(label="KL2(3) 300×600", stirrup="Φ8@100/200(2)", long="2Φ22;4Φ22", side="G4Φ12"),
]))
add("1#楼三层1-1剖面图", "结施-14", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL1(2)", dim="300×600", stirrup="Φ8@100/200(2)", top="上部纵筋 2Φ22", bottom="下部纵筋 4Φ22", side="G4Φ12"),
]))
add("1#楼屋面梁配筋图", "结施-15", "结构", kind="beam_plan", texts=["1-1"], blocks=_mk_beams([
    dict(label="WKL1(2) 250×600", stirrup="Φ8@100(2)", long="2Φ20;3Φ20", side="G2Φ12"),
]))
add("1#楼楼梯结构详图", "结施-16", "结构", kind="detail", texts=["LT1", "楼梯", "配筋 Φ10@150", "平台板"])

# ============================ 1#楼：给排水 ============================
add("1#楼给水系统图", "水施-01", "给排水", texts=["1#楼", "WL-1", "WL-2", "JL-1", "水表", "阀门"])
add("1#楼排水系统图", "水施-02", "给排水", texts=["1#楼", "WL-1", "WL-2", "FL-1", "地漏"])
add("1#楼雨水系统图", "水施-03", "给排水", texts=["1#楼", "YL-1", "YL-2", "雨水斗"])
add("1#楼一层给排水平面图", "水施-04", "给排水", texts=["WL-1", "WL-2", "JL-1", "FL-1", "卫生间", "水表"])
add("1#楼二层给排水平面图", "水施-05", "给排水", texts=["WL-1", "WL-2", "JL-1", "FL-1", "卫生间"])
add("1#楼屋面排水平面图", "水施-06", "给排水", texts=["YL-1", "YL-2", "雨水斗", "屋面"])

# ============================ 1#楼：电气 / 暖通 ============================
add("1#楼强电配电系统图", "电施-01", "电气", texts=["1#楼", "AL1", "AL2", "AL3", "AL4", "AP1", "AP2", "配电箱"])
add("1#楼弱电系统图", "电施-02", "电气", texts=["1#楼", "RD1", "RD2", "TP1", "信息箱"])
add("1#楼一层照明平面图", "电施-05", "电气", texts=["AL1", "AL2", "AL3", "照明灯具", "开关"])
add("1#楼二层照明平面图", "电施-06", "电气", texts=["AL2", "AL3", "AL4", "照明灯具", "开关"])
add("1#楼一层动力平面图", "电施-07", "电气", texts=["AP1", "AP2", "动力配电箱", "管线"])
add("1#楼一层弱电平面图", "电施-08", "电气", texts=["RD1", "RD2", "TP1", "信息箱", "网络"])
add("1#楼屋面照明平面图", "电施-09", "电气", texts=["AL4", "投光灯", "屋面照明"])
add("1#楼空调水系统图", "暖施-01", "暖通", texts=["1#楼", "KT1", "KT2", "冷冻水", "风机盘管"])
add("1#楼一层空调风管平面图", "暖施-04", "暖通", texts=["KT1", "KT2", "风口", "风管", "风机盘管"])

# ============================ 2#楼：同图号不同楼号 ============================
add("2#楼一层平面图", "建施-03", "建筑", block_frame=True, texts=[
    "±0.000", "客厅", "卧室", "楼梯间", "卫生间", "1-1", "2-2", "详见建施-20"])
add("2#楼一层梁配筋图", "结施-04", "结构", kind="beam_plan", texts=["1-1", "2-2"], blocks=_mk_beams([
    dict(label="KL1(2) 350×800", stirrup="Φ12@100/200(4)", long="2Φ25+(2Φ14);5Φ25", side="G6Φ14"),
    dict(label="KL2(2) 300×650", stirrup="Φ8@100/200(2)", long="2Φ20;4Φ20", side="G4Φ12"),
]))
add("2#楼一层1-1剖面图", "结施-06", "结构", kind="section", blocks=_mk_beams([
    dict(label="KL1(2)", dim="350×800", stirrup="Φ12@100/200(4)", top="上部纵筋 2Φ25", bottom="下部纵筋 5Φ25", side="G6Φ14"),
]))
add("2#楼一层给排水平面图", "水施-04", "给排水", texts=["WL-1", "WL-2", "JL-1", "FL-1", "卫生间"])
add("2#楼一层照明平面图", "电施-05", "电气", texts=["AL1", "AL2", "照明灯具"])
add("2#楼一层卫生间大样图", "建施-20", "建筑", kind="detail", texts=["卫生间", "地漏", "大样B"])


def add_sheet(msp, doc, origin, spec, rng):
    ox, oy = origin
    layer = "梁平法标注" if spec["kind"] == "beam_plan" else (
        "剖面标注" if spec["kind"] == "section" else (
            "大样标注" if spec["kind"] == "detail" else "建筑-墙体"))
    if spec["discipline"] == "结构":
        layer = "结构说明" if "说明" in spec["title"] else ("板钢筋" if "板" in spec["title"] else (
            "柱配筋" if "柱" in spec["title"] else ("基础" if "基础" in spec["title"] else layer)))
    if spec["discipline"] == "给排水":
        layer = "给水系统" if "系统" in spec["title"] else "给水平面"
    if spec["discipline"] == "电气":
        layer = "配电系统" if "系统" in spec["title"] else "电气管线"
    if spec["discipline"] == "暖通":
        layer = "暖通"

    if spec.get("block_frame"):
        bname = "A1图框"
        if bname not in doc.blocks:
            blk = doc.blocks.new(bname)
            blk.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": "图框"})
            for tag, y in (("图名", 5600), ("图号", 4200), ("专业", 2800), ("比例", 1400)):
                blk.add_attdef(tag, insert=(44000, y), dxfattribs={"height": 700, "layer": "图签"})
        ins = msp.add_blockref(bname, origin, dxfattribs={"layer": "图框"})
        ins.add_attrib("图名", spec["title"], insert=(ox + 45500, oy + 5600), dxfattribs={"height": 700, "layer": "图签"})
        ins.add_attrib("图号", spec["no"], insert=(ox + 45500, oy + 4200), dxfattribs={"height": 700, "layer": "图签"})
        ins.add_attrib("专业", spec["discipline"], insert=(ox + 45500, oy + 2800), dxfattribs={"height": 700, "layer": "图签"})
        ins.add_attrib("比例", "1:100", insert=(ox + 45500, oy + 1400), dxfattribs={"height": 700, "layer": "图签"})
    else:
        msp.add_lwpolyline([(ox, oy), (ox + W, oy), (ox + W, oy + H), (ox, oy + H)],
                           close=True, dxfattribs={"layer": "图框"})
        msp.add_lwpolyline([(ox + 43000, oy + 800), (ox + 43000, oy + 6500),
                            (ox + 59500, oy + 6500), (ox + 59500, oy + 800)],
                           close=True, dxfattribs={"layer": "图签"})
        for txt, y in [(f"图名：{spec['title']}", 5600), (f"图号：{spec['no']}", 4200),
                       (f"专业：{spec['discipline']}", 2800), ("比例：1:100", 1400)]:
            msp.add_text(txt, height=650, dxfattribs={"layer": "图签"}).set_placement((ox + 43500, oy + y))

    # 轴网
    for i in range(5):
        x = 5000 + i * 7500
        msp.add_line((ox + x, oy + 8000), (ox + x, oy + 33000), dxfattribs={"layer": "轴网"})
    for j in range(4):
        y = 8000 + j * 7000
        msp.add_line((ox + 5000, oy + y), (ox + 40000, oy + y), dxfattribs={"layer": "轴网"})

    # 图名
    msp.add_text(spec["title"], height=1300, dxfattribs={"layer": "图名"}).set_placement((ox + 5000, oy + 3500))

    # 内容文字（空间位置 + 打乱创建顺序）
    items = []
    if spec["kind"] in ("beam_plan", "section"):
        for i, b in enumerate(spec["blocks"]):
            col, row = i % 3, i // 3
            block_items = _beam_section_block(col, row, b) if spec["kind"] == "section" else _beam_plan_block(col, row, b)
            items.extend(block_items)
        for k, t in enumerate(spec["texts"]):
            items.append((t, 35000 + (k % 2) * 5000, 8000 + (k // 2) * 2500))
    else:
        for k, t in enumerate(spec["texts"]):
            items.append((t, 5000 + (k % 4) * 9500, 30000 - (k // 4) * 4200))
    rng.shuffle(items)
    for t, x, y in items:
        msp.add_text(t, height=500, dxfattribs={"layer": layer}).set_placement((ox + x, oy + y))


def build_complex(path: Path, cols: int = 5, seed: int = 20261221) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    for name, color in LAYERS:
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    msp = doc.modelspace()
    rng = random.Random(seed)
    for i, spec in enumerate(SPECS):
        row, col = divmod(i, cols)
        origin = (col * (W + GAP), -row * (H + GAP))
        add_sheet(msp, doc, origin, spec, rng)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(path))
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="生成复杂整套图纸压力测试 DXF（两栋楼 46 张）")
    ap.add_argument("--out", "-o", default="complex_project.dxf")
    ap.add_argument("--cols", type=int, default=5)
    args = ap.parse_args()
    p = build_complex(Path(args.out), cols=args.cols)
    print(f"已生成复杂压力测试 DXF: {p}（{len(SPECS)} 张图）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())