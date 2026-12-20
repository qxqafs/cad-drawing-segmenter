#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cad_extract.py — 从 cad-drawing-segmenter 输出目录提取构件参数，生成 model.json（v2.1.0）

输入：cad_segmenter.py 的输出目录（result.json + segments/*.dxf）
能力：按标准标注语法识别 柱/基础/基础梁/梁/板/墙/门窗/楼梯 + 给排水/消防/暖通/电气 管道风管桥架配管设备，
      并按楼层/轴网转换为统一米制坐标。识别规则全部显式列出，未匹配标注写入 meta.extraction.unmatched。
真实施工图：先用 cad-drawing-segmenter 分类分割，再由 AI 按 adapters/prompt/model-extraction-prompt.md
输出同结构 model_spec.json，可绕开对本标注语法的依赖。

用法：
  python3 cad_extract.py --segment-dir /tmp/building_seg_out --out /tmp/building_model_spec.json
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from model_schema import VERSION, CATEGORY_MAP, DEFAULT_SETTINGS  # noqa: E402
from quantities import parse_stirrup  # noqa: E402

RE_COL = re.compile(r"^([A-Za-z]+\d+)(?:\([^)]*\))?\s+(\d+)×(\d+)\s+(.+?)\s*@([A-Za-z]\d+)$")
RE_PILE = re.compile(r"^([A-Za-z]+\d+)\s+D(\d+)\s+L(\d+)\s+@([A-Za-z]\d+)$")
RE_FOOT = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)×(\d+)(?:\s+(.+?))?\s+@([A-Za-z]\d+)$")
RE_BEAM = re.compile(r"^([A-Za-z]+\d+)(?:\((\d+)\))?\s+(\d+)×(\d+)\s+(.+?)\s+@([A-Za-z]\d+)-([A-Za-z]\d+)$")
RE_SLAB = re.compile(r"^([A-Za-z]+\d+)\s+h=(\d+)\s+(.+)\s+@([A-Za-z]\d+)-([A-Za-z]\d+)$")
RE_WALL = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)\s+(\d+(?:\.\d+)?)\s*(.*?)@([A-Za-z]\d+)-([A-Za-z]\d+)$")
RE_OPEN = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)\s+@([A-Za-z]\d+)(?:-([A-Za-z]\d+))?$")
RE_STAIR = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)\s+(\d+)\s+@([A-Za-z]\d+)$")
RE_MEP_LINEAR = re.compile(r"^(\S+)\s+(.+?)\s+([A-Za-z]\d+)\(([-\d.]+)\)-([A-Za-z]\d+)\(([-\d.]+)\)$")
RE_EQUIP = re.compile(r"^(\S+)\s+(\S+)\s+(\d+)×(\d+)×(\d+)\s+@([A-Za-z]\d+)(?:\s+z=([-\d.]+))?$")
RE_VALVE = re.compile(r"^(\S+)\s+DN(\d+)\s+@([A-Za-z]\d+)(?:\s+z=([-\d.]+))?$")

ALL_STOREYS = [("F1", "一层", 0.0, 3.6), ("F2", "二层", 3.6, 3.6)]


def _text_value(e) -> str:
    if e.dxftype() == "MTEXT":
        return e.plain_text().strip()
    return str(e.dxf.text).strip()


def _text_pos(e) -> Tuple[float, float]:
    try:
        ap = e.dxf.get("align_point", None)
        if ap is not None and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)):
            return float(ap[0]), float(ap[1])
    except Exception:
        pass
    ins = e.dxf.insert
    return float(ins[0]), float(ins[1])


def _infer_storey(title: str, floor: str = "") -> str:
    t = (title or "") + " " + (floor or "")
    if "二层" in t or "2层" in t:
        return "F2"
    if "三层" in t or "3层" in t:
        return "F3"
    return "F1"


def _parse_grid_from_sheet(msp) -> Dict[str, Tuple[float, float]]:
    pts: Dict[str, Tuple[float, float]] = {}
    for e in msp.query("TEXT MTEXT"):
        layer = str(e.dxf.get("layer", ""))
        if "轴网" not in layer and "轴线" not in layer:
            continue
        txt = _text_value(e)
        m = re.match(r"^([A-Za-z]+)(\d+)$", txt)
        if not m:
            continue
        x, y = _text_pos(e)
        pts[f"{m.group(1).upper()}{m.group(2)}"] = (x, y)
    if len(pts) < 2:
        return {}
    minx = min(p[0] for p in pts.values()); miny = min(p[1] for p in pts.values())
    return {k: (round((p[0] - minx) / 1000.0, 3), round((p[1] - miny) / 1000.0, 3)) for k, p in pts.items()}


def _grid_axes(grid: Dict[str, Tuple[float, float]]) -> Dict[str, Dict[str, float]]:
    xs: Dict[str, float] = {}; ys: Dict[str, float] = {}
    for label, (x, y) in grid.items():
        m = re.match(r"^([A-Za-z]+)(\d+)$", label)
        if m:
            xs.setdefault(m.group(1).upper(), x)
            ys.setdefault(m.group(2), y)
    return {"x": dict(sorted(xs.items(), key=lambda kv: kv[1])), "y": dict(sorted(ys.items(), key=lambda kv: kv[1]))}


def _storey_info(sid: str):
    for s in ALL_STOREYS:
        if s[0] == sid:
            return s
    return ("F1", "一层", 0.0, 3.6)


def _parse_rebar_tokens(rest: str) -> Dict[str, Any]:
    """通用：返回 {main, stirrup, top, bottom, side}"""
    tokens = [t for t in re.split(r"\s+", rest.strip()) if t]
    out: Dict[str, Any] = {}
    for tok in tokens:
        if "@" in tok and not tok.startswith(("V:", "H:")):
            out["stirrup"] = tok
        elif tok.startswith(("G", "N")) and re.search(r"\d+[A-Za-z]\d+|G\d", tok):
            out["side"] = tok[1:] if tok[0] in "GN" else tok
        elif ";" in tok:
            a, b = tok.split(";", 1)
            out["top"] = a; out["bottom"] = b
        elif re.search(r"\d+[ABCDEΦφ]\d+", tok):
            out.setdefault("main", tok)
    return out


def _slab_rebar(rest: str) -> Dict[str, str]:
    rb: Dict[str, str] = {}
    parts = [p.strip() for p in rest.split(";") if p.strip()]
    for p in parts:
        if ":" in p:
            k, v = p.split(":", 1)
            k = k.strip().upper()
            if k in ("B", "BOTTOM", "X", "Y"):
                rb["bottom_x"] = v.strip(); rb["bottom_y"] = v.strip()
            elif k in ("T", "TOP"):
                rb["top_x"] = v.strip(); rb["top_y"] = v.strip()
            elif k in ("BX", "BOTTOM_X"):
                rb["bottom_x"] = v.strip()
            elif k in ("BY", "BOTTOM_Y"):
                rb["bottom_y"] = v.strip()
            elif k in ("TX", "TOP_X"):
                rb["top_x"] = v.strip()
            elif k in ("TY", "TOP_Y"):
                rb["top_y"] = v.strip()
        else:
            rb["bottom_x"] = p; rb["bottom_y"] = p
    return rb


def _point_to_seg_dist(px, py, x1, y1, x2, y2) -> float:
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _mep_system(layer: str, name: str) -> str:
    if "给水" in layer: return "给水"
    if "排水" in layer: return "排水"
    if "消防" in layer: return "消防"
    if "空调水" in layer: return "空调水"
    if "空调风" in layer: return "空调风"
    if "防排烟" in layer: return "防排烟"
    if "通风" in layer: return "通风"
    if "火灾报警" in layer: return "火灾报警"
    if "弱电" in layer: return "弱电"
    if "强电" in layer: return "强电"
    if "配管" in layer:
        up = name.upper()
        if up.startswith("RD") or "弱电" in name: return "弱电"
        if up.startswith("FAS") or "火灾" in name: return "火灾报警"
        return "强电"
    return "强电"


def extract_from_segment_dir(seg_dir: str) -> Dict[str, Any]:
    seg = Path(seg_dir)
    result = json.loads((seg / "result.json").read_text(encoding="utf-8"))
    sheets = result.get("sheets", [])
    # 1) 全局网格：取第一张含 >=2 个轴网交点的图纸
    grid: Dict[str, Tuple[float, float]] = {}
    for sh in sheets:
        fp = seg / (sh.get("export_file") or "")
        if not fp.exists():
            continue
        doc = ezdxf.readfile(str(fp))
        g = _parse_grid_from_sheet(doc.modelspace())
        if len(g) >= 2:
            grid = g
            break
    if not grid:
        raise ValueError("未能在分割图纸中找到轴网交点标注（图层含“轴网/轴线”的 A1/B2 形式文字）")
    axes = _grid_axes(grid)

    elements: List[Dict[str, Any]] = []
    counters: Dict[str, int] = {}
    unmatched: List[Dict[str, str]] = []
    parsed = 0
    seen = set()

    def add(el: Dict[str, Any]) -> None:
        nonlocal parsed
        key = (el["storey"], el["kind"], el.get("name"), json.dumps(el["geometry"], sort_keys=True, ensure_ascii=False))
        if key in seen:
            return
        seen.add(key)
        prefix = {"column": "COL", "footing": "FDN", "pile": "PILE", "pile_cap": "CAP", "beam": "BEAM",
                  "slab": "SLAB", "wall": "WALL", "door": "DOOR", "window": "WIN", "stair": "STAIR",
                  "pipe": "PIPE", "duct": "DUCT", "cable_tray": "TRAY", "conduit": "COND",
                  "equipment": "EQ", "valve": "VALVE"}.get(el["kind"], "EL")
        k = f"{el['storey']}-{prefix}"
        counters[k] = counters.get(k, 0) + 1
        el["id"] = f"{k}-{counters[k]:02d}"
        elements.append(el)
        parsed += 1

    for sh in sheets:
        cls = sh.get("classification") or {}
        title = cls.get("title", "")
        no = cls.get("drawing_no") or sh.get("sheet_no", "")
        fp = seg / (sh.get("export_file") or "")
        if not fp.exists():
            continue
        doc = ezdxf.readfile(str(fp))
        msp = doc.modelspace()
        sheet_grid = _parse_grid_from_sheet(msp) or grid
        storey = _infer_storey(title, cls.get("floor", ""))
        _, sname, elev, height = _storey_info(storey)
        top_z = elev + height
        # 该层墙缓存，供门窗找宿主
        walls_here = [e for e in elements if e["kind"] == "wall" and e["storey"] == storey]

        for ent in msp.query("TEXT MTEXT"):
            layer = str(ent.dxf.get("layer", ""))
            txt = _text_value(ent)
            if not txt:
                continue
            source = {"sheet": sh.get("sheet_id"), "title": title, "drawing_no": no, "layer": layer}
            try:
                if layer == "GTJ-柱":
                    m = RE_COL.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, w, d, rest, gname = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4), m.group(5).upper()
                    if gname not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x, y = sheet_grid[gname]
                    rb = _parse_rebar_tokens(rest)
                    up = name.upper()
                    cat = "构造柱" if up.startswith("GZ") else ("暗柱" if up.startswith("AZ") else "框架柱")
                    add({"kind": "column", "category": cat, "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": elev, "width": w / 1000.0, "depth": d / 1000.0, "height": height},
                         "rebar": {"main": rb.get("main", ""), "stirrup": rb.get("stirrup", "")},
                         "concrete_grade": "C30", "source": source, "confidence": 0.95})
                elif layer == "GTJ-基础":
                    mp = RE_PILE.match(txt)
                    if mp:
                        name, dia, L, gname = mp.group(1), int(mp.group(2)), int(mp.group(3)), mp.group(4).upper()
                        if gname in sheet_grid:
                            x, y = sheet_grid[gname]
                            add({"kind": "pile", "category": "桩", "discipline": "structure", "storey": storey, "name": name,
                                 "geometry": {"x": x, "y": y, "z": 0.0, "width": dia / 1000.0, "depth": dia / 1000.0,
                                              "height": L / 1000.0, "diameter": dia / 1000.0},
                                 "concrete_grade": "C35", "source": source, "confidence": 0.95})
                        continue
                    m = RE_FOOT.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, w, d, h, rest, gname = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), (m.group(5) or ""), m.group(6).upper()
                    if gname not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x, y = sheet_grid[gname]
                    up = name.upper()
                    if up.startswith("CT"): cat = "承台"
                    elif up.startswith(("TJ", "TJB")): cat = "条形基础"
                    elif up.startswith(("FB", "FBP")): cat = "筏板基础"
                    else: cat = "独立基础"
                    kind = "pile_cap" if cat == "承台" else "footing"
                    rebar = {"bottom": rest.strip()} if rest.strip() else {}
                    add({"kind": kind, "category": cat, "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": 0.0, "width": w / 1000.0, "depth": d / 1000.0, "height": h / 1000.0},
                         "rebar": rebar, "concrete_grade": "C30", "source": source, "confidence": 0.94})
                elif layer in ("GTJ-梁", "GTJ-基础梁"):
                    m = RE_BEAM.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, _, w, h, rest, ga, gb = m.group(1), m.group(2), int(m.group(3)), int(m.group(4)), m.group(5), m.group(6).upper(), m.group(7).upper()
                    if ga not in sheet_grid or gb not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    rb = _parse_rebar_tokens(rest)
                    up = name.upper()
                    if layer == "GTJ-基础梁" or up.startswith(("JCL", "JC")): cat = "基础梁"
                    elif up.startswith("WKL"): cat = "屋面框架梁"
                    elif up.startswith("KL"): cat = "框架梁"
                    elif up.startswith("LL"): cat = "连梁"
                    elif up.startswith("QL"): cat = "圈梁"
                    elif up.startswith("GL"): cat = "过梁"
                    else: cat = "非框架梁"
                    z1 = 0.0 if cat == "基础梁" else top_z
                    add({"kind": "beam", "category": cat, "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x1": x1, "y1": y1, "z1": z1, "x2": x2, "y2": y2, "z2": z1, "width": w / 1000.0, "height": h / 1000.0},
                         "rebar": {"top": rb.get("top", ""), "bottom": rb.get("bottom", ""), "stirrup": rb.get("stirrup", ""), "side": rb.get("side", "")},
                         "concrete_grade": "C30", "source": source, "confidence": 0.93})
                elif layer == "GTJ-板":
                    m = RE_SLAB.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, h, rest, ga, gb = m.group(1), int(m.group(2)), m.group(3), m.group(4).upper(), m.group(5).upper()
                    if ga not in sheet_grid or gb not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    x0, y0 = min(x1, x2), min(y1, y2); w, d = abs(x2 - x1), abs(y2 - y1)
                    cat = "悬挑板" if name.upper().startswith("XB") else "现浇板"
                    add({"kind": "slab", "category": cat, "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x0, "y": y0, "z": top_z, "width": w, "depth": d, "thickness": h / 1000.0},
                         "rebar": _slab_rebar(rest), "concrete_grade": "C30", "source": source, "confidence": 0.93})
                elif layer == "GTJ-墙":
                    m = RE_WALL.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, t, H, rest, ga, gb = m.group(1), int(m.group(2)), float(m.group(3)), m.group(4) or "", m.group(5).upper(), m.group(6).upper()
                    if ga not in sheet_grid or gb not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    up = name.upper()
                    cat = "剪力墙" if up.startswith(("Q", "JLQ", "QZ")) and not up.startswith(("QL", "QZ")) else ("剪力墙" if up.startswith(("JLQ", "QZ")) or re.match(r"^Q\d", up) else "砌体墙")
                    rb: Dict[str, Any] = {}
                    mv = re.search(r"V:(\S+)", rest); mh = re.search(r"H:(\S+)", rest)
                    if mv: rb["vertical"] = mv.group(1)
                    if mh: rb["horizontal"] = mh.group(1)
                    el = {"kind": "wall", "category": cat, "discipline": "structure" if cat == "剪力墙" else "architecture",
                          "storey": storey, "name": name,
                          "geometry": {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "z1": elev, "z2": elev, "thickness": t / 1000.0, "height": H, "bottom_z": elev},
                          "rebar": rb, "concrete_grade": "C30" if cat == "剪力墙" else "", "source": source, "confidence": 0.9}
                    if cat == "砌体墙":
                        el["material"] = "masonry"
                    add(el)
                    walls_here = [e for e in elements if e["kind"] == "wall" and e["storey"] == storey]
                elif layer in ("GTJ-门", "GTJ-窗"):
                    m = RE_OPEN.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, w, h, ga, gb = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4).upper(), (m.group(5) or "").upper()
                    if ga not in sheet_grid or (gb and gb not in sheet_grid):
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    if gb:
                        ax, ay = sheet_grid[ga]; bx, by = sheet_grid[gb]
                        cx, cy = (ax + bx) / 2.0, (ay + by) / 2.0
                        angle = math.degrees(math.atan2(by - ay, bx - ax))
                    else:
                        cx, cy = sheet_grid[ga]; angle = 0.0
                    # 找宿主墙：先端点匹配，再最近墙
                    host = None
                    for wall in walls_here:
                        wg = wall["geometry"]
                        if gb:
                            e1 = (round(wg["x1"], 2), round(wg["y1"], 2)); e2 = (round(wg["x2"], 2), round(wg["y2"], 2))
                            if {e1, e2} == {(round(sheet_grid[ga][0], 2), round(sheet_grid[ga][1], 2)), (round(sheet_grid[gb][0], 2), round(sheet_grid[gb][1], 2))}:
                                host = wall; break
                        else:
                            if _point_to_seg_dist(cx, cy, wg["x1"], wg["y1"], wg["x2"], wg["y2"]) < 0.25:
                                host = wall; break
                    if host is None:
                        best = None
                        for wall in walls_here:
                            wg = wall["geometry"]
                            dist = _point_to_seg_dist(cx, cy, wg["x1"], wg["y1"], wg["x2"], wg["y2"])
                            if best is None or dist < best[0]:
                                best = (dist, wall)
                        if best and best[0] <= 2.0:
                            host = best[1]
                    if host:
                        wg = host["geometry"]
                        angle = math.degrees(math.atan2(wg["y2"] - wg["y1"], wg["x2"] - wg["x1"]))
                    kind = "door" if layer == "GTJ-门" else "window"
                    z = elev + (0.9 if kind == "window" else 0.0)
                    add({"kind": kind, "category": "门" if kind == "door" else "窗", "discipline": "architecture", "storey": storey, "name": name,
                         "geometry": {"x": cx, "y": cy, "z": z, "width": w / 1000.0, "height": h / 1000.0, "angle_deg": angle,
                                      "host_id": host["id"] if host else None},
                         "source": source, "confidence": 0.9 if host else 0.7})
                elif layer == "GTJ-楼梯":
                    m = RE_STAIR.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, w, d, t, gname = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5).upper()
                    if gname not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x, y = sheet_grid[gname]
                    add({"kind": "stair", "category": "楼梯", "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": elev, "width": w / 1000.0, "depth": d / 1000.0, "thickness": t / 1000.0},
                         "rebar": {"bottom_x": "C10@150", "bottom_y": "C10@150"}, "concrete_grade": "C30", "source": source, "confidence": 0.9})
                elif layer == "GQI-设备":
                    m = RE_EQUIP.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, label, w, d, h, gname, ztxt = m.group(1), m.group(2), int(m.group(3)), int(m.group(4)), int(m.group(5)), m.group(6).upper(), m.group(7)
                    if gname not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x, y = sheet_grid[gname]
                    z = float(ztxt) if ztxt is not None else elev
                    if "配电箱" in label: cat = "配电箱"
                    elif "弱电" in label or name.upper().startswith("RD"): cat = "弱电设备"
                    elif "排烟" in label or "消防" in label: cat = "消防设备"
                    elif "泵" in label: cat = "给水设备"
                    elif "空调" in label or "机组" in label or "新风" in label: cat = "暖通设备"
                    else: cat = "其他"
                    sysmap = {"给水设备": "给水", "消防设备": "消防", "配电箱": "强电", "弱电设备": "弱电", "暖通设备": "空调", "其他": "其他"}
                    add({"kind": "equipment", "category": cat, "discipline": "mep", "system": sysmap[cat], "storey": storey, "name": name,
                         "tags": [label],
                         "geometry": {"x": x, "y": y, "z": z, "width": w / 1000.0, "depth": d / 1000.0, "height": h / 1000.0},
                         "source": source, "confidence": 0.92})
                elif layer == "GQI-阀门":
                    m = RE_VALVE.match(txt)
                    if not m:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, dn, gname, ztxt = m.group(1), int(m.group(2)), m.group(3).upper(), m.group(4)
                    if gname not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x, y = sheet_grid[gname]
                    add({"kind": "valve", "category": "阀门", "discipline": "mep", "system": "给水", "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": float(ztxt) if ztxt else elev + 1.0, "width": 0.3, "depth": 0.3, "height": 0.5, "diameter_mm": dn},
                         "source": source, "confidence": 0.9})
                elif layer.startswith("GQI-"):
                    m = RE_MEP_LINEAR.match(txt)
                    if not m:
                        if any(k in txt for k in ("示意", "仅示意", "系统图")):
                            continue
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    name, spec, ga, za, gb, zb = m.group(1), m.group(2).strip(), m.group(3).upper(), float(m.group(4)), m.group(5).upper(), float(m.group(6))
                    if ga not in sheet_grid or gb not in sheet_grid:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    sysname = _mep_system(layer, name)
                    base = {"discipline": "mep", "system": sysname, "storey": storey, "name": name,
                            "geometry": {"x1": x1, "y1": y1, "z1": za, "x2": x2, "y2": y2, "z2": zb},
                            "source": source, "confidence": 0.92}
                    if spec.upper().startswith("DN"):
                        dn = re.match(r"DN\s*(\d+)", spec, re.I)
                        d_mm = int(dn.group(1)) if dn else 100
                        cat = {"给水": "给水管道", "排水": "排水管道", "消防": "消防管道", "空调水": "空调水管道"}.get(sysname, "给水管道")
                        base.update({"kind": "pipe", "category": cat, "material": "steel"})
                        base["geometry"]["diameter_mm"] = d_mm
                        add(base)
                    elif spec.upper().startswith("PC"):
                        pc = re.match(r"PC\s*(\d+)", spec, re.I)
                        d_mm = int(pc.group(1)) if pc else 20
                        base.update({"kind": "conduit", "category": "电气配管", "material": "plastic"})
                        base["geometry"]["diameter_mm"] = d_mm
                        base["geometry"]["wires"] = 3
                        add(base)
                    elif "×" in spec:
                        m2 = re.match(r"(\d+)×(\d+)", spec)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        w_mm, h_mm = int(m2.group(1)), int(m2.group(2))
                        if "空调风" in layer or "防排烟" in layer or "通风" in layer:
                            cat = {"空调风": "空调风管", "防排烟": "防排烟风管", "通风": "通风风管"}.get(sysname, "空调风管")
                            base.update({"kind": "duct", "category": cat, "material": "galvanized_steel"})
                            base["geometry"].update({"width_mm": w_mm, "height_mm": h_mm})
                            add(base)
                        else:
                            base.update({"kind": "cable_tray", "category": "电缆桥架", "material": "steel"})
                            base["geometry"].update({"width_mm": w_mm, "height_mm": h_mm})
                            add(base)
                    else:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt})
            except Exception as ex:  # 单个标注解析失败不拖垮整张图
                unmatched.append({"sheet": no, "layer": layer, "text": txt, "error": str(ex)})

    # 未找到洞口的门窗去掉 None host_id（避免宿主校验失败）
    for e in elements:
        if e["geometry"].get("host_id") is None:
            e["geometry"].pop("host_id", None)

    spec = {
        "meta": {
            "tool": "cad-building-modeler/extract",
            "version": VERSION,
            "project": "两层框架建筑（CAD 自动提取）",
            "generated_at": "2026-12-21",
            "source_segment_dir": str(seg_dir),
            "extraction": {"sheets": len(sheets), "elements": len(elements), "parsed_labels": parsed,
                           "unmatched_count": len(unmatched), "unmatched": unmatched[:60]},
        },
        "settings": dict(DEFAULT_SETTINGS),
        "storeys": [{"id": sid, "name": sname, "elevation": elev, "height": h} for sid, sname, elev, h in ALL_STOREYS],
        "grids": axes,
        "elements": elements,
    }
    return spec


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description="从 cad_segmenter 输出目录提取建筑模型参数")
    ap.add_argument("--segment-dir", required=True, help="cad_segmenter.py 输出目录（含 result.json 与 segments/）")
    ap.add_argument("--out", "-o", default="./extracted_model_spec.json")
    args = ap.parse_args(argv)
    spec = extract_from_segment_dir(args.segment_dir)
    Path(args.out).write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    ex = spec["meta"]["extraction"]
    print(f"已提取 {ex['elements']} 个构件（解析标注 {ex['parsed_labels']} 条，未匹配 {ex['unmatched_count']} 条）：{args.out}")
    if ex["unmatched"]:
        print("未匹配示例：")
        for u in ex["unmatched"][:8]:
            print("  ", u)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())