#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_dxf.py — 导出广联达 GTJ/GQI 友好的分层二维 DXF（glodon_cad_import.dxf）
                 与三维线框/实体示意 DXF（model_3d.dxf），v2.7.0

广联达导入定位：
  - glodon_cad_import.dxf 是给 GTJ/GQI “添加图纸 / 导入图纸”的二维 CAD：
    每层一张平面，按广联达识别习惯分层（GTJ-柱边线/梁边线/板边线/墙边线/基础/门窗…，
    GQI-给水/排水/消防/强电/弱电/火灾报警/空调水/空调风/防排烟/设备），带标注文字。
    GTJ/GQI 目前只能把 DXF/DWG 作为“图纸”导入，再用智能识别或手绘转为原生构件；
    本 DXF 已把构件尺寸/编号标注放在标准图层，可显著减少识别整理工作。
  - model_3d.dxf 是三维示意（按专业分层），给 CAD/BIM 查看，不是广联达原生模型格式。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

from model_schema import VERSION, segment_length_2d, segment_length_3d
import mep_rules

LAYER_COLORS = {
    "GTJ-轴网": 8, "GTJ-柱边线": 1, "GTJ-柱标注": 1, "GTJ-梁边线": 3, "GTJ-梁标注": 3,
    "GTJ-板边线": 5, "GTJ-板标注": 5, "GTJ-墙边线": 4, "GTJ-墙标注": 4,
    "GTJ-基础": 30, "GTJ-基础梁": 30, "GTJ-门": 6, "GTJ-窗": 6, "GTJ-楼梯": 2,
    "GQI-给水": 5, "GQI-排水": 4, "GQI-消防": 1, "GQI-空调水": 3,
    "GQI-空调风": 2, "GQI-防排烟": 1, "GQI-通风": 2,
    "GQI-强电": 1, "GQI-弱电": 6, "GQI-火灾报警": 1, "GQI-配管": 4,
    "GQI-弱电配管": 6, "GQI-火灾报警配管": 1,
    "GQI-设备": 7, "GQI-阀门": 7,
    "IFC-建筑": 8, "IFC-结构": 3, "IFC-给排水": 5, "IFC-电气": 1, "IFC-暖通": 2,
    "IFC-钢筋": 1,
}


def _ensure_layers(doc, names: List[str]) -> None:
    for n in names:
        if n not in doc.layers:
            doc.layers.add(n, color=LAYER_COLORS.get(n, 7))


def _grid_axes(model: Dict[str, Any]) -> Tuple[List[Tuple[str, float]], List[Tuple[str, float]]]:
    g = model.get("grids") or {}
    xs: List[Tuple[str, float]] = []
    ys: List[Tuple[str, float]] = []
    if isinstance(g, dict) and "x" in g and "y" in g:
        xs = [(str(k), float(v)) for k, v in g["x"].items()]
        ys = [(str(k), float(v)) for k, v in g["y"].items()]
        xs.sort(key=lambda t: t[1]); ys.sort(key=lambda t: t[1])
    elif isinstance(g, dict):
        for k, v in g.items():
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                xs.append((str(k), float(v[0]))); ys.append((str(k), float(v[1])))
    return xs, ys


def _text(msp, txt: str, x: float, y: float, height: float, layer: str,
          align=TextEntityAlignment.MIDDLE_CENTER) -> None:
    t = msp.add_text(txt, height=height, dxfattribs={"layer": layer})
    t.set_placement((x, y), align=align)


def _add_rect(msp, x: float, y: float, w: float, d: float, layer: str) -> None:
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + d), (x, y + d)], close=True, dxfattribs={"layer": layer})


def _mep_layer(e: Dict[str, Any]) -> str:
    sys = e.get("system", "其他")
    k = e["kind"]
    if k == "conduit":
        return {"弱电": "GQI-弱电配管", "火灾报警": "GQI-火灾报警配管"}.get(sys, "GQI-配管")
    if k == "valve":
        return "GQI-阀门"
    if k == "equipment":
        return "GQI-设备"
    if k == "cable_tray":
        return {"强电": "GQI-强电", "弱电": "GQI-弱电", "火灾报警": "GQI-火灾报警"}.get(sys, "GQI-强电")
    if k == "duct":
        return {"空调风": "GQI-空调风", "防排烟": "GQI-防排烟", "通风": "GQI-通风"}.get(sys, "GQI-空调风")
    if k == "pipe":
        # v2.7：热水/中水并入 GQI-给水，采暖并入 GQI-空调水；管材/连接方式见 gqi_pipe_schedule.csv
        return mep_rules.gqi_layer_for_pipe(sys)
    return "GQI-设备"


def _new_glodon_doc():
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4  # mm
    _ensure_layers(doc, list(LAYER_COLORS))
    return doc


def _beam_annotation_lines(e: Dict[str, Any]) -> List[str]:
    """生成 GTJ 可提取的平法集中标注（按官方帮助：名称(跨数) 截面 / 箍筋 / 上下通长筋 / 侧面筋）。"""
    g = e["geometry"]
    rb = e.get("rebar") or {}
    b = g["width"] * 1000.0
    h = g["height"] * 1000.0
    lines = [f"{e['name']}(1) {b:.0f}×{h:.0f}"]
    stir = rb.get("stirrup") or ""
    if stir:
        lines.append(str(stir))
    top = rb.get("top") or rb.get("main") or ""
    bottom = rb.get("bottom") or ""
    if top or bottom:
        lines.append(f"{top};{bottom}".strip(";"))
    side = str(rb.get("side") or "").strip()
    if side:
        lines.append(side if side[0] in "GN" else f"G{side}")
    return lines


def _draw_storey_plan(msp, model: Dict[str, Any], elements: List[Dict[str, Any]], s: Dict[str, Any],
                      ox: float, oy: float, sub_label: str = "") -> None:
    """在 (ox, oy) 处绘制一个楼层的广联达识别底图。P(x,y) 以楼层左下轴交点为原点，1m=1000 单位。"""
    xs, ys = _grid_axes(model)
    span_x = (max([x for _, x in xs], default=0.0) - min([x for _, x in xs], default=0.0)) or 12.0
    P = lambda x, y: (ox + x * 1000.0, oy + y * 1000.0)
    suffix = f"  [{sub_label}]" if sub_label else ""
    _text(msp, f"楼层：{s['name']}  标高 {s.get('elevation', 0.0):.3f}m  层高 {s.get('height', 3.6):.3f}m{suffix}",
          ox + 6000, oy + 14000, 450, "GTJ-轴网", TextEntityAlignment.LEFT)
    _text(msp, f"广联达 GTJ/GQI 算量识别底图 — {s['name']}{suffix}（单位：mm，比例 1:100）",
          ox + 6000, oy + 13200, 320, "GTJ-轴网", TextEntityAlignment.LEFT)
    # 轴网
    gx0, gx1 = (xs[0][1] if xs else 0.0), (xs[-1][1] if xs else span_x)
    gy0, gy1 = (ys[0][1] if ys else 0.0), (ys[-1][1] if ys else 8.0)
    for name, x in xs:
        msp.add_line(P(x, gy0 - 0.8), P(x, gy1 + 0.8), dxfattribs={"layer": "GTJ-轴网"})
        _text(msp, name, P(x, gy0 - 1.1)[0], P(x, gy0 - 1.1)[1], 300, "GTJ-轴网")
    for name, y in ys:
        msp.add_line(P(gx0 - 0.8, y), P(gx1 + 0.8, y), dxfattribs={"layer": "GTJ-轴网"})
        _text(msp, name, P(gx0 - 1.1, y)[0], P(gx0 - 1.1, y)[1], 300, "GTJ-轴网")
    for name, x in xs:
        for n2, y in ys:
            _text(msp, f"{name}{n2}", P(x, y)[0] + 120, P(x, y)[1] + 120, 160, "GTJ-轴网", TextEntityAlignment.LEFT)
    by_id = {e["id"]: e for e in model["elements"]}
    for e in elements:
        g = e["geometry"]
        k = e["kind"]
        if k == "column":
            w, d = g["width"], g["depth"]
            _add_rect(msp, P(g["x"] - w / 2, g["y"] - d / 2)[0], P(g["x"] - w / 2, g["y"] - d / 2)[1], w * 1000, d * 1000, "GTJ-柱边线")
            _text(msp, f"{e['name']} {w*1000:.0f}×{d*1000:.0f}", P(g["x"], g["y"] + d / 2 + 0.35)[0], P(g["x"], g["y"] + d / 2 + 0.35)[1],
                  200, "GTJ-柱标注")
        elif k in {"footing", "pile_cap"}:
            w, d = g["width"], g["depth"]
            _add_rect(msp, P(g["x"] - w / 2, g["y"] - d / 2)[0], P(g["x"] - w / 2, g["y"] - d / 2)[1], w * 1000, d * 1000, "GTJ-基础")
            _text(msp, f"{e['name']} {w*1000:.0f}×{d*1000:.0f}×{g['height']*1000:.0f}", P(g["x"], g["y"] + d / 2 + 0.35)[0], P(g["x"], g["y"] + d / 2 + 0.35)[1], 200, "GTJ-基础")
        elif k == "pile":
            dia = g.get("diameter", g.get("width", 0.5))
            msp.add_circle(P(g["x"], g["y"]), dia / 2 * 1000, dxfattribs={"layer": "GTJ-基础"})
            _text(msp, f"{e['name']} D{dia*1000:.0f} L{g['height']*1000:.0f}", P(g["x"], g["y"])[0], P(g["x"], g["y"])[1], 160, "GTJ-基础")
        elif k == "beam":
            L = segment_length_2d(g)
            b = g["width"]
            dx, dy = (g["x2"] - g["x1"]) / L, (g["y2"] - g["y1"]) / L
            nx, ny = -dy * b / 2, dx * b / 2
            pts = [P(g["x1"] + nx, g["y1"] + ny), P(g["x2"] + nx, g["y2"] + ny),
                   P(g["x2"] - nx, g["y2"] - ny), P(g["x1"] - nx, g["y1"] - ny)]
            layer_edge = "GTJ-基础梁" if e["category"] == "基础梁" else "GTJ-梁边线"
            layer_txt = "GTJ-基础梁" if e["category"] == "基础梁" else "GTJ-梁标注"
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer_edge})
            mx, my = (g["x1"] + g["x2"]) / 2 + nx * 2.0, (g["y1"] + g["y2"]) / 2 + ny * 2.0
            # 多行平法集中标注：沿梁法向依次排布，GTJ「提取集中标注」可整组提取
            for li, line in enumerate(_beam_annotation_lines(e)):
                _text(msp, line, P(mx, my)[0], P(mx, my)[1] - li * 260.0, 185, layer_txt, TextEntityAlignment.MIDDLE_CENTER)
        elif k == "slab":
            _add_rect(msp, P(g["x"], g["y"])[0], P(g["x"], g["y"])[1], g["width"] * 1000, g["depth"] * 1000, "GTJ-板边线")
            _text(msp, f"{e['name']} h={g['thickness']*1000:.0f}", P(g["x"] + g["width"] / 2, g["y"] + g["depth"] / 2)[0],
                  P(g["x"] + g["width"] / 2, g["y"] + g["depth"] / 2)[1], 200, "GTJ-板标注")
        elif k == "stair":
            _add_rect(msp, P(g["x"], g["y"])[0], P(g["x"], g["y"])[1], g["width"] * 1000, g["depth"] * 1000, "GTJ-楼梯")
            _text(msp, f"{e['name']} 楼梯 {g['width']*1000:.0f}×{g['depth']*1000:.0f}",
                  P(g["x"] + g["width"] / 2, g["y"] + g["depth"] / 2)[0],
                  P(g["x"] + g["width"] / 2, g["y"] + g["depth"] / 2)[1], 200, "GTJ-楼梯")
        elif k == "wall":
            L = segment_length_2d(g)
            t = g.get("thickness", 0.2)
            if L < 1e-9:
                continue
            dx, dy = (g["x2"] - g["x1"]) / L, (g["y2"] - g["y1"]) / L
            nx, ny = -dy * t / 2, dx * t / 2
            pts = [P(g["x1"] + nx, g["y1"] + ny), P(g["x2"] + nx, g["y2"] + ny),
                   P(g["x2"] - nx, g["y2"] - ny), P(g["x1"] - nx, g["y1"] - ny)]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "GTJ-墙边线"})
            mx, my = (g["x1"] + g["x2"]) / 2, (g["y1"] + g["y2"]) / 2
            _text(msp, f"{e['name']} {t*1000:.0f} {e['category']}", P(mx, my + t / 2 + 0.25)[0], P(mx, my + t / 2 + 0.25)[1], 170, "GTJ-墙标注")
        elif k in {"door", "window"}:
            layer = "GTJ-门" if k == "door" else "GTJ-窗"
            w = g["width"]
            host = by_id.get(g.get("host_id") or "")
            th = float((host or {}).get("geometry", {}).get("thickness", 0.2) or 0.2)
            ang = math.radians(g.get("angle_deg", 0.0))
            cx, cy = math.cos(ang), math.sin(ang)
            x1, y1 = g["x"] - cx * w / 2, g["y"] - cy * w / 2
            x2, y2 = g["x"] + cx * w / 2, g["y"] + cy * w / 2
            nx, ny = -cy * th / 2, cx * th / 2
            pts = [P(x1 + nx, y1 + ny), P(x2 + nx, y2 + ny), P(x2 - nx, y2 - ny), P(x1 - nx, y1 - ny)]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
            _text(msp, f"{e['name']} {w*1000:.0f}×{g['height']*1000:.0f}", P(g["x"], g["y"] + 0.3)[0], P(g["x"], g["y"] + 0.3)[1], 150, layer)
        elif k in {"pipe", "conduit"}:
            layer = _mep_layer(e)
            p1, p2 = P(g["x1"], g["y1"]), P(g["x2"], g["y2"])
            spec = mep_rules.spec_label(e)  # v2.7：保留原图管径标注（DN/De/dn/Φ×t/PC/JDG/KBG）
            riser = mep_rules.is_riser(e)
            if riser or math.dist(p1, p2) < 1.0:
                # 立管：圆 + “编号 管径 立管”，GQI「水系统图/识别立管」按系统编号+圆识别
                msp.add_circle(p1, 120, dxfattribs={"layer": layer})
                label = f"{e['name']} {spec} 立管" if riser else f"{e['name']} {spec}"
                _text(msp, label, p1[0] + 160, p1[1] + 180, 160, layer, TextEntityAlignment.LEFT)
                if riser:
                    _text(msp, f"立管 H={float(g.get('z2', 0.0)) - float(g.get('z1', 0.0)):g}m",
                          p1[0] + 160, p1[1] - 180, 120, layer, TextEntityAlignment.LEFT)
            else:
                msp.add_line(p1, p2, dxfattribs={"layer": layer})
                mx, my = (g["x1"] + g["x2"]) / 2, (g["y1"] + g["y2"]) / 2
                _text(msp, f"{e['name']} {spec}", P(mx, my + 0.18)[0], P(mx, my + 0.18)[1], 160, layer)
        elif k in {"duct", "cable_tray"}:
            layer = _mep_layer(e)
            L = segment_length_2d(g)
            wm = (g.get("width_mm", 800.0) if k == "duct" else g.get("width_mm", 300.0)) / 1000.0
            if L < 1e-9:
                msp.add_circle(P(g["x1"], g["y1"]), max(wm * 500, 50.0), dxfattribs={"layer": layer})
            else:
                dx, dy = (g["x2"] - g["x1"]) / L, (g["y2"] - g["y1"]) / L
                nx, ny = -dy * wm / 2, dx * wm / 2
                pts = [P(g["x1"] + nx, g["y1"] + ny), P(g["x2"] + nx, g["y2"] + ny),
                       P(g["x2"] - nx, g["y2"] - ny), P(g["x1"] - nx, g["y1"] - ny)]
                msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
            spec = f"{g.get('width_mm', 0):g}×{g.get('height_mm', 0):g}"
            mx, my = (g["x1"] + g["x2"]) / 2, (g["y1"] + g["y2"]) / 2
            _text(msp, f"{e['name']} {spec}", P(mx, my)[0], P(mx, my)[1], 160, layer)
        elif k == "equipment":
            layer = _mep_layer(e)
            w, d = g.get("width", 0.8), g.get("depth", 0.6)
            _add_rect(msp, P(g["x"] - w / 2, g["y"] - d / 2)[0], P(g["x"] - w / 2, g["y"] - d / 2)[1], w * 1000, d * 1000, layer)
            _text(msp, f"{e['name']} {e['category']} {w*1000:.0f}×{d*1000:.0f}×{g.get('height', 0)*1000:.0f}",
                  P(g["x"], g["y"])[0], P(g["x"], g["y"])[1], 150, layer)
        elif k == "valve":
            layer = _mep_layer(e)
            msp.add_circle(P(g["x"], g["y"]), 120, dxfattribs={"layer": layer})
            dn = g.get("diameter_mm")
            _text(msp, f"{e['name']} " + (f"DN{dn:g}" if dn else "阀门"), P(g["x"], g["y"] + 0.25)[0], P(g["x"], g["y"] + 0.25)[1], 150, layer)


def export_glodon_dxf(model: Dict[str, Any], path: str) -> None:
    """全部楼层汇总的 GTJ/GQI 识别底图（每层一张平面，左右排布；另推荐 glodon_cad/ 单层单专业文件）。"""
    doc = _new_glodon_doc()
    msp = doc.modelspace()
    xs, _ = _grid_axes(model)
    span_x = (max([x for _, x in xs], default=0.0) - min([x for _, x in xs], default=0.0)) or 12.0
    for idx, s in enumerate(model["storeys"]):
        ox = (idx * (max(span_x, 12.0) + 6.0)) * 1000.0
        els = [e for e in model["elements"] if e["storey"] == s["id"]
               or (e.get("is_riser") and s["id"] in (e.get("spans_storeys") or []))]
        _draw_storey_plan(msp, model, els, s, ox, 0.0)
    doc.saveas(path)


def gqi_professional_group(e: Dict[str, Any]) -> Optional[str]:
    """把安装构件映射到 GQI 专业分组；用于输出 GQI-楼层-专业.dxf。"""
    if e.get("discipline") != "mep":
        return None
    sysn = str(e.get("system", "") or "")
    if sysn == "火灾报警":
        return "消防电"
    if sysn in {"强电", "弱电"}:
        return "电气"
    if sysn in {"空调", "空调水", "空调风", "防排烟", "通风"}:
        return "暖通"
    return mep_rules.gqi_professional_group(sysn)


def export_gqi_system_schematics(model: Dict[str, Any], out_dir: str) -> List[Dict[str, Any]]:
    """v2.7：按专业导出系统示意图（竖线+“编号 管径 起标高~终标高 立管”），供 GQI「水系统图」选取立管。"""
    root = Path(out_dir) / "gqi_system"
    root.mkdir(parents=True, exist_ok=True)
    risers = [e for e in model.get("elements", []) if e.get("kind") == "pipe" and mep_rules.is_riser(e)]
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for e in risers:
        grp = gqi_professional_group(e) or "其他"
        groups.setdefault(grp, []).append(e)
    out: List[Dict[str, Any]] = []
    storeys = model.get("storeys", [])
    for grp, items in groups.items():
        doc = _new_glodon_doc()
        msp = doc.modelspace()
        _ensure_layers(doc, sorted({_mep_layer(e) for e in items}))
        _text(msp, f"GQI 水系统图立管示意 — {grp}（cad-building-modeler v{VERSION}，单位：mm）",
              -500, 18500, 320, "GTJ-轴网", TextEntityAlignment.LEFT)
        _text(msp, "选法：GQI 水系统图 → 选择本图 → 点选立管竖线 + “编号 管径 起~终标高 立管”标注 → 核对系统编号/规格/起终标高",
              -500, 17600, 200, "GTJ-轴网", TextEntityAlignment.LEFT)
        # 楼层标高参考线（GTJ-轴网层，便于人工核对；不参与 GQI 管道选择）
        for st in storeys:
            y = float(st.get("elevation", 0.0)) * 1000.0
            msp.add_line((-400, y), (len(items) * 3500 + 1200, y), dxfattribs={"layer": "GTJ-轴网"})
            _text(msp, f"{st.get('name', st.get('id', ''))} {float(st.get('elevation', 0.0)):.3f}",
                  -1200, y, 140, "GTJ-轴网", TextEntityAlignment.RIGHT)
        for i, e in enumerate(items, 1):
            x = i * 3500.0
            g = e["geometry"]
            z1, z2 = float(g.get("z1", 0.0)), float(g.get("z2", 0.0))
            lo, hi = min(z1, z2), max(z1, z2)
            y1, y2 = lo * 1000.0, hi * 1000.0
            if y2 - y1 < 500:
                y2 = y1 + 500
            layer = _mep_layer(e)
            msp.add_line((x, y1), (x, y2), dxfattribs={"layer": layer})
            msp.add_circle((x, y2), 90, dxfattribs={"layer": layer})
            label = f"{e['name']} {mep_rules.spec_label(e)} {lo:.3f}~{hi:.3f} 立管"
            _text(msp, label, x + 120, y2 + 260, 170, layer, TextEntityAlignment.LEFT)
            # 竖线旁标系统编号（GQI 识别系统编号常取竖线旁文字）
            _text(msp, str(e.get("system_no") or e["name"]), x - 120, (y1 + y2) / 2, 150, layer, TextEntityAlignment.RIGHT)
        fn = f"GQI-系统图-{grp}.dxf"
        doc.saveas(str(root / fn))
        out.append({"file": f"gqi_system/{fn}", "software": "GQI", "kind": "system_schematic",
                    "professional": f"系统图-{grp}", "risers": len(items),
                    "layers": sorted({e.dxf.layer for e in msp if e.dxf.layer not in {"GTJ-轴网", "0"}})})
    return out


def export_glodon_package(model: Dict[str, Any], out_dir: str) -> List[Dict[str, Any]]:
    """按「单层 GTJ + 单层单专业 GQI」拆分导出 DXF，符合广联达按层拆图、逐层定位识别的习惯。"""
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    info: List[Dict[str, Any]] = []
    order = ["给排水", "暖通", "电气", "消防", "消防电", "其他"]
    for s in model["storeys"]:
        sid = s["id"]
        gtj_els = [e for e in model["elements"] if e["storey"] == sid and e["discipline"] in {"structure", "architecture"}]
        if gtj_els:
            doc = _new_glodon_doc()
            _draw_storey_plan(doc.modelspace(), model, gtj_els, s, 0.0, 0.0, sub_label="GTJ 土建")
            fn = f"GTJ-{sid}.dxf"
            doc.saveas(str(root / fn))
            info.append({"file": fn, "software": "GTJ", "storey": s["name"], "storey_id": sid,
                         "professional": "土建", "elements": len(gtj_els),
                         "layers": sorted({e.dxf.layer for e in doc.modelspace() if e.dxf.layer != "GTJ-轴网" and e.dxf.layer != "0"})})
        for grp in order:
            # v2.7：跨层立管在它服务的每一层 GQI 文件中都画“圆+编号+管径+立管”，便于逐层识别/布置
            els = [e for e in model["elements"]
                   if (e["storey"] == sid or (e.get("is_riser") and sid in (e.get("spans_storeys") or [])))
                   and gqi_professional_group(e) == grp]
            if not els:
                continue
            doc = _new_glodon_doc()
            _draw_storey_plan(doc.modelspace(), model, els, s, 0.0, 0.0, sub_label=f"GQI {grp}")
            fn = f"GQI-{sid}-{grp}.dxf"
            doc.saveas(str(root / fn))
            info.append({"file": fn, "software": "GQI", "storey": s["name"], "storey_id": sid,
                         "professional": grp, "elements": len(els),
                         "layers": sorted({e.dxf.layer for e in doc.modelspace() if e.dxf.layer != "GTJ-轴网" and e.dxf.layer != "0"})})
    sys_info = export_gqi_system_schematics(model, str(root))
    # 图层 → GTJ/GQI 识别动作对照表（给 Windows 客户端逐项照着识别）
    layer_rows = [
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-轴网", "建筑轴网", "先提取轴网并定位到 (0,0)，再识别构件", "每层文件均带轴网，CAD 单位 mm"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-柱边线", "柱轮廓（闭合矩形）", "识别柱 → 提取柱边线", "框架柱/构造柱/暗柱/端柱同名编号"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-柱标注", "柱编号与截面", "识别柱 → 提取柱标注", "格式：KZ1 500×500"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-墙边线", "剪力墙/砌体墙", "识别墙 → 提取墙边线", "含墙厚与高度方向按楼层高"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-墙标注", "墙编号/厚度/材质", "识别墙 → 提取墙标注", "格式：Q1 200 剪力墙"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-梁边线", "梁轮廓线", "识别梁 → 提取梁边线", "先墙柱后梁，梁顶标高按层顶"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-梁标注", "梁集中标注（多行平法）", "识别梁 → 提取梁集中标注", "首行 KL1(1) 300×700，后续箍筋/通长筋/侧面筋；原位标注在独立文本"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-基础梁", "基础梁（含集中标注）", "识别基础梁 → 提取边线+标注", "与 GTJ-梁边线分开图层，避免并入楼层框架梁"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-板边线", "现浇板轮廓（闭合多段线）", "识别板 → 提取板边线", "闭合多段线，可点选自动识别板"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-板标注", "板编号/厚度", "识别板 → 提取板标注", "格式：LB1 h=120"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-基础", "独立基础/承台/桩", "识别基础 → 提取基础边线/标注", "基础层文件；桩按圆柱直径绘制"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-门", "门洞口（闭合矩形）", "识别门窗洞 → 提取门窗洞边线", "先砌体墙，再识别门窗洞；标签 M1021 1000×2100"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-窗", "窗洞口（闭合矩形）", "识别门窗洞 → 提取门窗洞边线", "标签 C1515 1500×1500，窗台高在表格备注"),
        ("GTJ", "GTJ-<楼层>.dxf", "GTJ-楼梯", "楼梯间轮廓", "识别楼梯 → 按板式/梁式楼梯补参数", "平面轮廓 + 标签，梯段踏步需在属性中确认"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-给水 / GQI-排水 / GQI-消防 / GQI-空调水", "管道（水平段）", "识别管道 → 按图层选取对应系统 → 提取管线", "保留原图管径标注 DN/De/dn/Φ×t；管材与连接方式见 glodon/gqi_pipe_schedule.csv"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-给水 / GQI-排水 / GQI-消防 / GQI-空调水", "立管（圆圈+编号+管径）", "水系统图→提取立管→按系统编号+平面圆智能布置立管 / 识别立管", "跨层立管在服务楼层均画圆（半径 120）；文字“编号 管径 立管”；起终标高/材质/连接方式见 glodon/gqi_riser_table.csv；变径立管按管径分段布置"),
        ("GQI", "gqi_system/GQI-系统图-<专业>.dxf", "GQI-给水 / GQI-排水 / GQI-消防 / GQI-空调水", "系统图立管（竖线+标高标注）", "水系统图 → 选择系统图 → 点选立管竖线与“编号 管径 起~终标高 立管”标注", "竖线高度=起终标高差（mm），顶部圆圈；标高参考线在 GTJ-轴网层；提取不到时按 glodon/gqi_riser_table.csv 手动输入"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-空调风 / GQI-防排烟 / GQI-通风", "风管（矩形截面）", "识别风管 → 提取风管边线", "标签含宽×高，单位为 mm"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-强电 / GQI-弱电 / GQI-火灾报警", "桥架", "识别桥架 → 提取桥架边线", "标签宽×高；弱电与火灾报警独立图层"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-配管 / GQI-弱电配管 / GQI-火灾报警配管", "配管（电线导管）", "识别电线导管 → 提取配管", "保留管型标注 PC/SC/JDG/KBG/MT/EMT 与管径；穿线根数/线缆规格见 glodon/gqi_components.csv"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-设备", "设备（配电箱/风机/泵等）", "识别设备 → 提取设备", "平面方框 + 名称/尺寸标签；设备表可用于核对"),
        ("GQI", "GQI-<楼层>-<专业>.dxf", "GQI-阀门", "阀门/附件", "识别阀门 → 提取阀门", "标签含 DN 规格；消防、给排水分开统计"),
    ]
    import csv as _csv
    with (root / "layer_mapping.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = _csv.writer(f)
        w.writerow(["软件", "适用文件", "图层", "对应构件/对象", "GTJ/GQI建议操作", "识别备注"])
        w.writerows(layer_rows)
    pkg = {
        "version": VERSION,
        "note": "每个 DXF 仅含一个楼层（或一个楼层的一个安装专业），原点与轴网一致，可直接在 GTJ/GQI 按层「添加图纸」；不是广联达原生文件。图层与识别动作见 layer_mapping.csv。",
        "layer_mapping_csv": "layer_mapping.csv",
        "gqi_riser_symbol": "圆半径 120 + 文本“编号 管径 立管”（同一管道图层），跨层立管在服务楼层均绘制；起终标高/管材/连接方式见 glodon/gqi_riser_table.csv",
        "files": info,
        "gtj_file_count": sum(1 for i in info if i["software"] == "GTJ"),
        "gqi_file_count": sum(1 for i in info if i["software"] == "GQI"),
        "system_schematic_files": sys_info,
        "gqi_system_file_count": len(sys_info),
    }
    (root / "glodon_cad_package.json").write_text(json.dumps(pkg, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


# ----------------------------- 3D DXF 示意 -----------------------------

def _box_faces(msp, corners: List[Tuple[float, float, float]], layer: str) -> None:
    """corners 顺序：底面 0-3（逆时针），顶面 4-7（对应）。按 6 个面画 3DFACE。"""
    faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    for f in faces:
        msp.add_3dface([corners[i] for i in f], dxfattribs={"layer": layer})


def _oriented_box(g: Dict[str, Any], x1, y1, z1, length, width, height, vertical_profile: bool = False) -> List[Tuple[float, float, float]]:
    """沿水平/空间轴线的长方体 8 角点。vertical_profile=True 时 X 向为高度（梁/风管竖向）。"""
    dx, dy, dz = x1[0] - y1[0], x1[1] - y1[1], x1[2] - y1[2]  # placeholder never used
    return []


def _box_from_segment(p1: Tuple[float, float, float], p2: Tuple[float, float, float],
                      up_h: float, side_w: float, bottom_centered: bool = True) -> List[Tuple[float, float, float]]:
    vx, vy, vz = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
    L = math.sqrt(vx * vx + vy * vy + vz * vz)
    if L < 1e-9:
        vx, vy, vz, L = 1.0, 0.0, 0.2, 1.0
    ux, uy, uz = vx / L, vy / L, vz / L
    # side vector = up × u  (horizontal perpendicular)
    sx, sy, sz = -uy, ux, 0.0
    sl = math.hypot(sx, sy)
    if sl < 1e-9:
        sx, sy, sz = 1.0, 0.0, 0.0
    else:
        sx, sy = sx / sl, sy / sl
    # vertical vector = u × side
    tx, ty, tz = uy * sz - uz * sy, uz * sx - ux * sz, ux * sy - uy * sx
    # bottom offset: for beams p1 z is bottom; box extends up only
    sw, sh = side_w / 2.0, up_h
    pts = []
    for zoff in (0.0, sh):
        for sgn_s in (-1, 1):
            for end in (0.0, L):
                pts.append((p1[0] + ux * end + sx * sw * sgn_s + tx * zoff,
                            p1[1] + uy * end + sy * sw * sgn_s + ty * zoff,
                            p1[2] + uz * end + sz * sw * sgn_s + tz * zoff))
    # 上述循环顺序不是底面0-3/顶面4-7，重排
    corners = []
    c = [(s, e) for s in (-1, 1) for e in (0.0, L)]
    # 底面：s=-1/e=0 (0), s=-1/e=L (1), s=1/e=L (2), s=1/e=0 (3)
    order = [(-1, 0.0), (-1, L), (1, L), (1, 0.0)]
    for zoff in (0.0, sh):
        for sgn_s, end in order:
            corners.append((p1[0] + ux * end + sx * sw * sgn_s + tx * zoff,
                            p1[1] + uy * end + sy * sw * sgn_s + ty * zoff,
                            p1[2] + uz * end + sz * sw * sgn_s + tz * zoff))
    return corners


def export_3d_dxf(model: Dict[str, Any], path: str) -> None:
    """三维示意 DXF：构件用 3DFACE 盒体/多边形柱线，钢筋用红色竖线/横线。"""
    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    _ensure_layers(doc, list(LAYER_COLORS))
    for e in model["elements"]:
        g = e["geometry"]
        k = e["kind"]
        layer = {"structure": "IFC-结构", "architecture": "IFC-建筑", "mep": "IFC-给排水"}.get(e["discipline"], "IFC-结构")
        if e["discipline"] == "mep":
            layer = {"给水": "IFC-给排水", "排水": "IFC-给排水", "消防": "IFC-给排水", "空调水": "IFC-给排水",
                     "强电": "IFC-电气", "弱电": "IFC-电气", "火灾报警": "IFC-电气",
                     "空调风": "IFC-暖通", "防排烟": "IFC-暖通", "通风": "IFC-暖通"}.get(e.get("system", ""), "IFC-结构")
        if k in {"column", "footing", "pile_cap", "equipment", "valve"}:
            x, y, z = g["x"], g["y"], g.get("z", 0.0)
            w, d, h = g["width"], g["depth"], g["height"]
            corners = [(x - w / 2, y - d / 2, z), (x + w / 2, y - d / 2, z), (x + w / 2, y + d / 2, z), (x - w / 2, y + d / 2, z),
                       (x - w / 2, y - d / 2, z + h), (x + w / 2, y - d / 2, z + h), (x + w / 2, y + d / 2, z + h), (x - w / 2, y + d / 2, z + h)]
            _box_faces(msp, corners, layer)
        elif k == "pile":
            dia = g.get("diameter", g.get("width", 0.5))
            x, y, z = g["x"], g["y"], g.get("z", 0.0)
            h = g["height"]
            r = dia / 2.0
            msp.add_circle((x, y, z), r, dxfattribs={"layer": layer})
            msp.add_circle((x, y, z + h), r, dxfattribs={"layer": layer})
            for sx, sy in ((r, 0), (-r, 0), (0, r), (0, -r)):
                msp.add_line((x + sx, y + sy, z), (x + sx, y + sy, z + h), dxfattribs={"layer": layer})
        elif k == "beam":
            L = segment_length_2d(g)
            p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
            _box_faces(msp, _box_from_segment(p1, p2, g["height"], g["width"]), layer)
        elif k == "wall":
            L = segment_length_2d(g)
            p1 = (g["x1"], g["y1"], g.get("bottom_z", 0.0))
            p2 = (g["x2"], g["y2"], g.get("bottom_z", 0.0))
            _box_faces(msp, _box_from_segment(p1, p2, g.get("height", 3.6), g.get("thickness", 0.2)), layer)
        elif k in {"slab", "stair"}:
            x, y, z = g["x"], g["y"], g.get("z", 0.0)
            w, d, t = g["width"], g["depth"], g["thickness"]
            corners = [(x, y, z), (x + w, y, z), (x + w, y + d, z), (x, y + d, z),
                       (x, y, z + t), (x + w, y, z + t), (x + w, y + d, z + t), (x, y + d, z + t)]
            _box_faces(msp, corners, layer)
        elif k in {"door", "window"}:
            ang = math.radians(g.get("angle_deg", 0.0))
            dx, dy = math.cos(ang), math.sin(ang)
            w = g["width"]
            p1 = (g["x"] - dx * w / 2, g["y"] - dy * w / 2, g.get("z", 0.0))
            p2 = (g["x"] + dx * w / 2, g["y"] + dy * w / 2, g.get("z", 0.0))
            _box_faces(msp, _box_from_segment(p1, p2, g["height"], 0.05), layer)
        elif k in {"pipe", "conduit"}:
            p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
            msp.add_polyline3d([p1, p2], dxfattribs={"layer": layer})
        elif k == "duct":
            p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
            _box_faces(msp, _box_from_segment(p1, p2, g.get("height_mm", 400.0) / 1000.0, g.get("width_mm", 800.0) / 1000.0), layer)
        elif k == "cable_tray":
            p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
            _box_faces(msp, _box_from_segment(p1, p2, g.get("height_mm", 100.0) / 1000.0, g.get("width_mm", 300.0) / 1000.0), layer)
        # 钢筋示意：柱纵筋四角红线 + 梁上下纵筋红线
        rb = e.get("rebar") or {}
        if k == "column" and rb.get("main"):
            b, h, H = g["width"], g["depth"], g["height"]
            z0 = g.get("z", 0.0) + 0.04
            z1 = g.get("z", 0.0) + H - 0.04
            for sx in (-1, 1):
                for sy in (-1, 1):
                    msp.add_line((g["x"] + sx * (b / 2 - 0.04), g["y"] + sy * (h / 2 - 0.04), z0),
                                 (g["x"] + sx * (b / 2 - 0.04), g["y"] + sy * (h / 2 - 0.04), z1),
                                 dxfattribs={"layer": "IFC-钢筋"})
        elif k == "beam":
            L = segment_length_2d(g)
            dx, dy = (g["x2"] - g["x1"]) / L, (g["y2"] - g["y1"]) / L
            nx, ny = -dy, dx
            b, h = g["width"], g["height"]
            z0 = g.get("z1", 0.0)
            for zz in (z0 + 0.04, z0 + h - 0.04):
                for off in (-b / 2 + 0.04, b / 2 - 0.04):
                    msp.add_line((g["x1"] + nx * off, g["y1"] + ny * off, zz),
                                 (g["x2"] + nx * off, g["y2"] + ny * off, zz),
                                 dxfattribs={"layer": "IFC-钢筋"})
    doc.saveas(path)


# ----------------------------- 3D 预览 PNG -----------------------------

def export_preview_png(model: Dict[str, Any], path: str) -> bool:
    """用 matplotlib 画三维轴测示意图（不依赖中文字体，图例用英文）。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    except Exception:
        return False
    fig = plt.figure(figsize=(12, 8), dpi=140)
    ax = fig.add_subplot(111, projection="3d")
    colors = {"column": "#d62728", "beam": "#1f77b4", "slab": "#9467bd", "wall": "#8c564b",
              "footing": "#7f7f7f", "pile_cap": "#7f7f7f", "pile": "#555555", "stair": "#ff7f0e",
              "door": "#e377c2", "window": "#17becf", "duct": "#2ca02c", "pipe": "#17becf",
              "cable_tray": "#bcbd22", "conduit": "#ffbb78", "equipment": "#e377c2", "valve": "#e377c2"}
    for e in model["elements"]:
        g, k = e["geometry"], e["kind"]
        col = colors.get(k, "#999999")
        alpha = 0.55 if k in {"slab", "wall", "beam"} else 0.85
        if k in {"column", "footing", "pile_cap", "equipment", "valve"}:
            x, y, z = g["x"], g["y"], g.get("z", 0.0)
            w, d, h = g["width"], g["depth"], g["height"]
            faces = []
            for zz in (z, z + h):
                faces_ring = [(x - w / 2, y - d / 2, zz), (x + w / 2, y - d / 2, zz), (x + w / 2, y + d / 2, zz), (x - w / 2, y + d / 2, zz)]
                faces.append(faces_ring)
            polys = [faces[0], faces[1],
                     [faces[0][0], faces[0][1], faces[1][1], faces[1][0]],
                     [faces[0][1], faces[0][2], faces[1][2], faces[1][1]],
                     [faces[0][2], faces[0][3], faces[1][3], faces[1][2]],
                     [faces[0][3], faces[0][0], faces[1][0], faces[1][3]]]
            ax.add_collection3d(Poly3DCollection(polys, facecolors=col, edgecolors="k", linewidths=0.15, alpha=alpha))
        elif k in {"slab", "stair"}:
            x, y, z = g["x"], g["y"], g.get("z", 0.0)
            w, d, t = g["width"], g["depth"], g["thickness"]
            b = [(x, y, z), (x + w, y, z), (x + w, y + d, z), (x, y + d, z)]
            tp = [(px, py, z + t) for px, py, _ in b]
            polys = [b, tp, [b[0], b[1], tp[1], tp[0]], [b[1], b[2], tp[2], tp[1]], [b[2], b[3], tp[3], tp[2]], [b[3], b[0], tp[0], tp[3]]]
            ax.add_collection3d(Poly3DCollection(polys, facecolors=col, edgecolors="k", linewidths=0.12, alpha=alpha))
        elif k == "beam":
            p1 = (g["x1"], g["y1"], g.get("z1", 0.0)); p2 = (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))
            corners = _box_from_segment(p1, p2, g["height"], g["width"])
            polys = [[corners[i] for i in f] for f in [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]]
            ax.add_collection3d(Poly3DCollection(polys, facecolors=col, edgecolors="k", linewidths=0.12, alpha=alpha))
        elif k == "wall":
            p1 = (g["x1"], g["y1"], g.get("bottom_z", 0.0)); p2 = (g["x2"], g["y2"], g.get("bottom_z", 0.0))
            corners = _box_from_segment(p1, p2, g.get("height", 3.6), g.get("thickness", 0.2))
            polys = [[corners[i] for i in f] for f in [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]]
            ax.add_collection3d(Poly3DCollection(polys, facecolors=col, edgecolors="k", linewidths=0.1, alpha=0.25))
        elif k in {"pipe", "conduit", "duct", "cable_tray"}:
            ax.plot([g["x1"], g["x2"]], [g["y1"], g["y2"]], [g.get("z1", 0.0), g.get("z2", g.get("z1", 0.0))], color=col, linewidth=1.8 if k != "conduit" else 0.8)
    # 范围与视角
    xs = [e["geometry"].get("x", e["geometry"].get("x1", 0)) for e in model["elements"]] + \
         [e["geometry"].get("x", e["geometry"].get("x2", 0)) + (e["geometry"].get("width", 0) if "x" in e["geometry"] else 0) for e in model["elements"]]
    ys = [e["geometry"].get("y", e["geometry"].get("y1", 0)) for e in model["elements"]] + \
         [e["geometry"].get("y", e["geometry"].get("y2", 0)) + (e["geometry"].get("depth", 0) if "y" in e["geometry"] else 0) for e in model["elements"]]
    zs = [s.get("elevation", 0) + s.get("height", 3.6) for s in model["storeys"]]
    ax.set_xlim(min(xs) - 1, max(xs) + 1); ax.set_ylim(min(ys) - 1, max(ys) + 1); ax.set_zlim(0, max(zs) + 1)
    ax.set_xlabel("X (m)"); ax.set_ylabel("Y (m)"); ax.set_zlabel("Z (m)")
    ax.view_init(elev=22, azim=-55)
    ax.set_title(f"Parametric Building Model - {model.get('meta', {}).get('project', '')} ({len(model['elements'])} elements)", fontsize=12)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return True