#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cad_segmenter.py — 建筑 CAD 图纸“分割 + 识别 + 分类”命令行工具

能力（全部本地运行，不上传图纸）：
  1. 识别图框：模型空间矩形图框 / 图框块(INSERT) / 布局(Paper Space) / 空白网格聚类兜底
  2. 逐张抽取：TEXT / MTEXT / ATTRIB / DIMENSION 文字、图层、块名
  3. 判定：专业（建筑/结构/给排水/电气/暖通/总图/装配式）、图种（平面图/梁配筋图/板配筋图/…）、
            构件（柱/墙柱/梁/板/梁板/楼梯/基础…）、楼层（一层/2~11层/标准层/屋面层/地下1层…）、图号、比例
  4. 输出：segments/*.dxf（逐张可编辑 DXF）+ result.json（含思考链）+ report.md + catalog.csv

用法示例：
  python cad_segmenter.py --input 项目结构.dxf --out ./output
  python cad_segmenter.py --input ./图纸目录 --out ./output
  python cad_segmenter.py --input 项目.dwg --out ./output --no-export
  python cad_segmenter.py --input 项目.dxf --out ./output --overrides overrides.json
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import math
import os
import re
import sys
import traceback
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    import ezdxf
    from ezdxf import bbox as _ezbbox
    from ezdxf.addons.importer import Importer
except Exception as _e:  # pragma: no cover
    sys.stderr.write("缺少依赖 ezdxf，请先执行: pip install -r requirements.txt\n" + str(_e) + "\n")
    raise

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cad_rules  # noqa: E402
import cad_relations  # noqa: E402
from cad_rules import TextItem, clean_text, classify_fields, floor_sort_value  # noqa: E402

try:
    import dwg_convert  # noqa: E402
except Exception:  # pragma: no cover
    dwg_convert = None

VERSION = cad_rules.VERSION

FRAME_BLOCK_RE = re.compile(r"图框|图签|标题栏|图幅|框|FRAME|BORDER|SHEET|TITLE|^A[0-4]|^TK|^GB|^JH", re.I)
TITLE_ATTRIB_RE = re.compile(r"图名|图号|TITLE|DWGNO|DRAWING_NO|SHEET_NO", re.I)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

BBox = Tuple[float, float, float, float]  # x0, y0, x1, y1


@dataclass
class Sheet:
    source: str
    bbox: BBox
    entities: List[Any] = field(default_factory=list)
    layout_name: str = ""
    method: str = ""
    in_frame: bool = True
    viewport_model_bbox: Optional[BBox] = None
    classification: Dict[str, Any] = field(default_factory=dict)
    sheet_id: int = 0
    export_file: str = ""
    entity_count: int = 0
    texts: List[TextItem] = field(default_factory=list)
    layers: List[str] = field(default_factory=list)
    blocks: List[str] = field(default_factory=list)
    attribs: Dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 几何与实体工具
# ---------------------------------------------------------------------------

def _valid_bbox(b: Optional[BBox]) -> bool:
    return b is not None and all(isinstance(v, (int, float)) and math.isfinite(v) for v in b)


def _union(boxes: Iterable[BBox]) -> Optional[BBox]:
    boxes = [b for b in boxes if _valid_bbox(b)]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _norm_box(b: BBox) -> BBox:
    x0, y0, x1, y1 = b
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    eps = max(1e-6, (x1 - x0) * 1e-6, (y1 - y0) * 1e-6)
    if x1 - x0 < eps:
        x0 -= 1.0
        x1 += 1.0
    if y1 - y0 < eps:
        y0 -= 1.0
        y1 += 1.0
    return (x0, y0, x1, y1)


def entity_bbox(e: Any) -> Optional[BBox]:
    try:
        b = _ezbbox.extents([e])
        if b.has_data:
            return _norm_box((b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y))
    except Exception:
        pass
    # 兜底：文字/块参照取插入点
    for attr in ("dxf.insert", "dxf.start", "dxf.center"):
        try:
            p = e.dxf.get(attr.split(".")[-1])
            if p is not None:
                x, y = float(p[0]), float(p[1])
                return _norm_box((x, y, x, y))
        except Exception:
            continue
    return None


def _box_area(b: BBox) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _box_center(b: BBox) -> Tuple[float, float]:
    return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)


def _point_in_box(p: Tuple[float, float], b: BBox, tol: float = 0.0) -> bool:
    return b[0] - tol <= p[0] <= b[2] + tol and b[1] - tol <= p[1] <= b[3] + tol


def _coverage(outer: BBox, inner: BBox) -> float:
    """inner 被 outer 覆盖的面积比例。"""
    ix0, iy0 = max(outer[0], inner[0]), max(outer[1], inner[1])
    ix1, iy1 = min(outer[2], inner[2]), min(outer[3], inner[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    a = _box_area(inner)
    return ((ix1 - ix0) * (iy1 - iy0) / a) if a > 0 else 0.0


def _box_gap(a: BBox, b: BBox) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


# ---------------------------------------------------------------------------
# 文字抽取
# ---------------------------------------------------------------------------

def _text_item_from_entity(e: Any, kind: str = "", tag: str = "") -> Optional[TextItem]:
    try:
        t = e.dxftype()
    except Exception:
        return None
    kind = kind or t
    txt = ""
    height = 0.0
    x = y = 0.0
    try:
        if t == "TEXT":
            txt = e.dxf.text
            height = float(e.dxf.get("height", 0.0) or 0.0)
            p = e.dxf.insert
        elif t == "MTEXT":
            txt = e.plain_text()
            height = float(e.dxf.get("char_height", 0.0) or 0.0)
            p = e.dxf.insert
        elif t == "ATTRIB":
            txt = e.dxf.text
            height = float(e.dxf.get("height", 0.0) or 0.0)
            p = e.dxf.insert
        elif t == "ATTDEF":
            txt = e.dxf.get("default", "")
            height = float(e.dxf.get("height", 0.0) or 0.0)
            p = e.dxf.insert
        elif t == "DIMENSION":
            txt = e.dxf.get("text", "")
            if txt in ("<>", " ", ""):
                return None
            p = e.dxf.get("text_midpoint", None) or e.dxf.get("defpoint", None)
            height = 0.0
        else:
            return None
        x, y = float(p[0]), float(p[1])
    except Exception:
        return None
    txt_clean = clean_text(txt)
    if not txt_clean:
        return None
    return TextItem(text=txt_clean, height=height, x=x, y=y,
                    layer=getattr(e.dxf, "layer", ""), kind=kind, tag=tag)


def extract_texts_and_attribs(entities: Sequence[Any], doc: Any = None) -> Tuple[List[TextItem], Dict[str, str], List[str], List[str]]:
    """返回 (texts, attribs, layers, blocks)。"""
    texts: List[TextItem] = []
    attribs: Dict[str, str] = {}
    layers: List[str] = []
    blocks: List[str] = []
    seen = set()
    block_def_cache: Dict[str, List[TextItem]] = {}

    for e in entities:
        try:
            layer = e.dxf.get("layer", "")
            if layer:
                layers.append(layer)
        except Exception:
            pass
        t = ""
        try:
            t = e.dxftype()
        except Exception:
            continue

        if t == "INSERT":
            try:
                bname = e.dxf.name
                blocks.append(bname)
                # 块属性（图签）
                for att in e.attribs:
                    item = _text_item_from_entity(att, kind="ATTRIB", tag=att.dxf.tag)
                    if item:
                        texts.append(item)
                        attribs[att.dxf.tag] = item.text
                # 图框块内的静态文字（“图名/图号”等，仅做佐证）
                if doc is not None and FRAME_BLOCK_RE.search(bname or "") and bname not in block_def_cache:
                    items: List[TextItem] = []
                    try:
                        blk = doc.blocks.get(bname)
                        if blk is not None:
                            for be in blk:
                                if be.dxftype() in ("TEXT", "MTEXT", "ATTDEF"):
                                    it = _text_item_from_entity(be, kind="BLOCK_TEXT")
                                    if it:
                                        items.append(it)
                    except Exception:
                        pass
                    block_def_cache[bname] = items
                if bname in block_def_cache:
                    texts.extend(block_def_cache[bname])
            except Exception:
                pass
            continue

        item = _text_item_from_entity(e)
        if item:
            key = (item.text, round(item.x, 1), round(item.y, 1), item.kind)
            if key not in seen:
                seen.add(key)
                texts.append(item)

    layers = list(dict.fromkeys(layers))
    blocks = list(dict.fromkeys(blocks))
    return texts, attribs, layers, blocks


# ---------------------------------------------------------------------------
# 图框识别
# ---------------------------------------------------------------------------

def _rect_from_lwpolyline(e: Any) -> Optional[BBox]:
    try:
        if e.dxftype() == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in e.get_points("xy")]
            closed = bool(e.closed)
        elif e.dxftype() == "POLYLINE":
            pts = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in e.vertices]
            closed = bool(e.is_closed)
        else:
            return None
    except Exception:
        return None
    if len(pts) < 4:
        return None
    if not closed and len(pts) >= 5 and abs(pts[0][0] - pts[-1][0]) < 1e-6 and abs(pts[0][1] - pts[-1][1]) < 1e-6:
        pts = pts[:-1]
    if len(pts) != 4:
        return None
    xs = sorted(set(round(p[0], 3) for p in pts))
    ys = sorted(set(round(p[1], 3) for p in pts))
    if len(xs) != 2 or len(ys) != 2:
        return None
    return _norm_box((xs[0], ys[0], xs[1], ys[1]))


def detect_frames(entities_b: List[Tuple[Any, Optional[BBox]]], min_size: float, aspect_max: float = 4.0) -> List[Dict[str, Any]]:
    """在模型空间实体中寻找图框候选（矩形多段线 / 图框块参照）。"""
    cands: List[Dict[str, Any]] = []
    for e, b in entities_b:
        if b is None:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if w < min_size or h < min_size:
            continue
        ratio = max(w / h, h / w) if h > 0 else 999
        if ratio > aspect_max:
            continue
        kind = None
        if e.dxftype() in ("LWPOLYLINE", "POLYLINE"):
            rb = _rect_from_lwpolyline(e)
            tol = max(1e-3, 1e-6 * max(w, h))
            if rb and all(abs(rb[i] - b[i]) <= tol for i in range(4)):
                kind = "rectangle"
        elif e.dxftype() == "INSERT":
            try:
                bname = e.dxf.name or ""
            except Exception:
                bname = ""
            has_title_attr = any(TITLE_ATTRIB_RE.search(a.dxf.tag or "") for a in getattr(e, "attribs", []))
            if FRAME_BLOCK_RE.search(bname) or has_title_attr:
                kind = "frame_block"
        if kind:
            cands.append({"bbox": b, "kind": kind, "area": _box_area(b), "entity": e})

    # 去重（相同 bbox）
    dedup: List[Dict[str, Any]] = []
    for c in sorted(cands, key=lambda x: x["area"], reverse=True):
        if any(_coverage(d["bbox"], c["bbox"]) > 0.98 and _coverage(c["bbox"], d["bbox"]) > 0.98 for d in dedup):
            continue
        dedup.append(c)

    # 剔除“总外框”：内部包含 >=2 个占比 >5% 的候选框
    filtered: List[Dict[str, Any]] = []
    for i, c in enumerate(dedup):
        inner = [d for j, d in enumerate(dedup)
                 if j != i and _coverage(c["bbox"], d["bbox"]) > 0.85 and d["area"] > 0.05 * c["area"]]
        if len(inner) >= 2:
            continue  # 集合外框，丢弃
        filtered.append(c)

    # 去掉被更大图框包含的内框（保留最外层单张图框）
    result: List[Dict[str, Any]] = []
    for c in sorted(filtered, key=lambda x: x["area"], reverse=True):
        if any(_coverage(r["bbox"], c["bbox"]) > 0.90 for r in result):
            continue
        result.append(c)
    # 按位置排序：从上到下、从左到右（图纸阅读顺序）
    result.sort(key=lambda c: (-round(c["bbox"][3] / max(1.0, min_size)), c["bbox"][0]))
    return result


# ---------------------------------------------------------------------------
# 网格聚类（无图框时兜底）
# ---------------------------------------------------------------------------

def grid_cluster(entities_b: List[Tuple[Any, Optional[BBox]]], grid_n: int = 420,
                 min_entities: int = 3) -> Tuple[List[Dict[str, Any]], List[Tuple[Any, Optional[BBox]]]]:
    """把模型空间按空白间隙聚类成若干“图纸块”。返回 (clusters, unassigned)。"""
    items = [(e, b) for e, b in entities_b if b is not None]
    raw_unassigned = [(e, b) for e, b in entities_b if b is None]
    if not items:
        return [], raw_unassigned
    total = _union([b for _, b in items])
    assert total is not None
    x0, y0, x1, y1 = total
    W, H = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    cell = max(W, H) / grid_n
    nx = max(1, min(grid_n, int(math.ceil(W / cell))))
    ny = max(1, min(grid_n, int(math.ceil(H / cell))))

    occ = [[False] * nx for _ in range(ny)]

    def cells_of(b: BBox) -> Tuple[int, int, int, int]:
        cx0 = max(0, min(nx - 1, int((b[0] - x0) / cell)))
        cx1 = max(0, min(nx - 1, int((b[2] - x0) / cell)))
        cy0 = max(0, min(ny - 1, int((b[1] - y0) / cell)))
        cy1 = max(0, min(ny - 1, int((b[3] - y0) / cell)))
        return cx0, cy0, cx1, cy1

    for _, b in items:
        cx0, cy0, cx1, cy1 = cells_of(b)
        for gy in range(cy0, cy1 + 1):
            row = occ[gy]
            for gx in range(cx0, cx1 + 1):
                row[gx] = True

    comp = [[-1] * nx for _ in range(ny)]
    comps: List[Dict[str, Any]] = []
    cid = 0
    for gy in range(ny):
        for gx in range(nx):
            if not occ[gy][gx] or comp[gy][gx] != -1:
                continue
            q = deque([(gx, gy)])
            comp[gy][gx] = cid
            minx = maxx = gx
            miny = maxy = gy
            cells = 0
            while q:
                x, y = q.popleft()
                cells += 1
                minx, maxx = min(minx, x), max(maxx, x)
                miny, maxy = min(miny, y), max(maxy, y)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        xx, yy = x + dx, y + dy
                        if 0 <= xx < nx and 0 <= yy < ny and occ[yy][xx] and comp[yy][xx] == -1:
                            comp[yy][xx] = cid
                            q.append((xx, yy))
            comps.append({
                "cid": cid, "cells": cells,
                "bbox": (x0 + minx * cell, y0 + miny * cell, x0 + (maxx + 1) * cell, y0 + (maxy + 1) * cell),
                "entities": [], "boxes": [],
            })
            cid += 1

    # 把实体分配到中心点所在的连通域
    pending: List[Tuple[Any, BBox]] = []
    for e, b in items:
        cx, cy = _box_center(b)
        gx = max(0, min(nx - 1, int((cx - x0) / cell)))
        gy = max(0, min(ny - 1, int((cy - y0) / cell)))
        c = comp[gy][gx]
        if c == -1:
            pending.append((e, b))
        else:
            comps[c]["entities"].append(e)
            comps[c]["boxes"].append(b)

    clusters = []
    for c in comps:
        bb = _union(c["boxes"])
        if bb:
            clusters.append({"bbox": bb, "entities": c["entities"], "boxes": c["boxes"], "area": _box_area(bb),
                             "cells": c["cells"]})

    # 迭代合并：小簇（如单独成簇的图名/说明）并入最近的大簇；阈值远小于相邻图纸间距
    diag = math.hypot(W, H)
    clusters.sort(key=lambda c: c["area"], reverse=True)
    merged: List[Dict[str, Any]] = clusters
    changed = True
    while changed and len(merged) > 1:
        changed = False
        merged.sort(key=lambda c: c["area"], reverse=True)
        for i in range(len(merged) - 1, 0, -1):
            small = merged[i]
            nearest = min(merged[:i], key=lambda m: _box_gap(m["bbox"], small["bbox"]))
            gap = _box_gap(nearest["bbox"], small["bbox"])
            if (small["area"] < 0.15 * nearest["area"] and gap <= 0.045 * diag) or gap <= 0.012 * diag:
                nearest["entities"].extend(small["entities"])
                nearest["boxes"].extend(small["boxes"])
                nearest["bbox"] = _union([nearest["bbox"], small["bbox"]]) or nearest["bbox"]
                nearest["area"] = _box_area(nearest["bbox"])
                merged.pop(i)
                changed = True
                break
    # 落在空白处的实体（如独立成行的图名）：就近并入 4.5% 对角线范围内的簇
    for e, b in pending:
        if not merged:
            raw_unassigned.append((e, b))
            continue
        nearest = min(merged, key=lambda m: _box_gap(m["bbox"], b))
        if _box_gap(nearest["bbox"], b) <= 0.045 * diag:
            nearest["entities"].append(e)
            nearest["boxes"].append(b)
            nearest["bbox"] = _union([nearest["bbox"], b]) or nearest["bbox"]
            nearest["area"] = _box_area(nearest["bbox"])
        else:
            raw_unassigned.append((e, b))

    # 仍然过小的孤立碎片（如零散说明文字）不作为图纸输出
    if merged:
        max_area = max(m["area"] for m in merged)
        keep: List[Dict[str, Any]] = []
        for m in merged:
            if len(m["entities"]) < min_entities and m["area"] < 0.02 * max_area:
                raw_unassigned.extend(zip(m["entities"], m["boxes"]))
            else:
                keep.append(m)
        merged = keep

    # 阅读顺序
    merged.sort(key=lambda c: (-c["bbox"][3], c["bbox"][0]))
    return merged, raw_unassigned


# ---------------------------------------------------------------------------
# 图纸（Sheet）识别：模型空间 + 布局
# ---------------------------------------------------------------------------

def _auto_min_frame(units: int) -> float:
    # $INSUNITS: 1=inch, 4=mm, 5=cm, 6=m
    if units == 6:
        return 5.0
    if units == 5:
        return 500.0
    if units == 1:
        return 200.0
    return 5000.0  # mm


def detect_modelspace_sheets(doc: Any, min_frame_size: Optional[float] = None,
                             use_grid: bool = True) -> List[Sheet]:
    msp = doc.modelspace()
    entities = list(msp)
    if not entities:
        return []
    try:
        units = int(doc.header.get("$INSUNITS", 4) or 4)
    except Exception:
        units = 4
    min_size = float(min_frame_size) if min_frame_size else _auto_min_frame(units)

    entities_b = [(e, entity_bbox(e)) for e in entities]
    frames = detect_frames(entities_b, min_size=min_size)
    sheets: List[Sheet] = []

    if frames:
        frame_boxes = [f["bbox"] for f in frames]
        assign: List[List[Tuple[Any, Optional[BBox]]]] = [[] for _ in frames]
        unassigned: List[Tuple[Any, Optional[BBox]]] = []
        areas = [_box_area(f["bbox"]) for f in frames]
        for e, b in entities_b:
            if b is None:
                continue
            center = _box_center(b)
            inside = [i for i, fb in enumerate(frame_boxes) if _point_in_box(center, fb, tol=max(1.0, min_size * 1e-5))]
            if inside:
                idx = min(inside, key=lambda i: areas[i])
                assign[idx].append((e, b))
                continue
            # 中心不在框内：按 50% 覆盖率归属
            cov = [(i, _coverage(frame_boxes[i], b)) for i in range(len(frames))]
            cov = [(i, v) for i, v in cov if v >= 0.5]
            if cov:
                idx = max(cov, key=lambda x: x[1])[0]
                assign[idx].append((e, b))
            else:
                unassigned.append((e, b))

        for i, f in enumerate(frames):
            ents = [e for e, _ in assign[i]]
            if len(ents) < 2:
                continue
            sheets.append(Sheet(source="modelspace", bbox=f["bbox"], entities=ents,
                                method=f"frame:{f['kind']}"))
        if len(unassigned) >= 5:
            ub = _union([b for _, b in unassigned if b])
            uents = [e for e, _ in unassigned]
            sheets.append(Sheet(source="modelspace", bbox=ub or (0, 0, 1, 1), entities=uents,
                                method="outside_frames", in_frame=False))
    elif use_grid:
        clusters, unassigned = grid_cluster(entities_b)
        if len(clusters) <= 1:
            bb = _union([b for _, b in entities_b if b]) or (0, 0, 1, 1)
            sheets.append(Sheet(source="modelspace", bbox=bb, entities=entities,
                                method="whole_modelspace"))
        else:
            for c in clusters:
                bb = _union(c["boxes"]) or c["bbox"]
                sheets.append(Sheet(source="modelspace", bbox=bb, entities=c["entities"],
                                    method="grid_cluster"))
            if len(unassigned) >= 5:
                ub = _union([b for _, b in unassigned if b]) or (0, 0, 1, 1)
                sheets.append(Sheet(source="modelspace", bbox=ub,
                                    entities=[e for e, _ in unassigned],
                                    method="grid_fragment", in_frame=False))
    else:
        bb = _union([b for _, b in entities_b if b]) or (0, 0, 1, 1)
        sheets.append(Sheet(source="modelspace", bbox=bb, entities=entities, method="whole_modelspace"))

    return sheets


def detect_paperspace_sheets(doc: Any) -> List[Sheet]:
    sheets: List[Sheet] = []
    try:
        layouts = list(doc.layouts)
    except Exception:
        return sheets
    for layout in layouts:
        if layout.name.lower() in ("model",):
            continue
        try:
            ents = list(layout)
        except Exception:
            ents = []
        if not ents:
            continue
        boxes = [(e, entity_bbox(e)) for e in ents]
        bb = _union([b for _, b in boxes if b])
        if bb is None:
            continue
        # 视口对应的模型空间范围
        vp_model_box: Optional[BBox] = None
        for e in ents:
            if e.dxftype() != "VIEWPORT":
                continue
            try:
                if int(e.dxf.get("id", 0)) == 1:
                    continue
                c = e.dxf.get("view_center_point", None)
                vh = float(e.dxf.get("view_height", 0) or 0)
                vw_paper = float(e.dxf.get("width", 0) or 0)
                vh_paper = float(e.dxf.get("height", 0) or 0)
                if c is None or vh <= 0 or vh_paper <= 0:
                    continue
                vw = vh * (vw_paper / vh_paper)
                box = (float(c[0]) - vw / 2, float(c[1]) - vh / 2,
                       float(c[0]) + vw / 2, float(c[1]) + vh / 2)
                vp_model_box = _union([x for x in (vp_model_box, box) if x]) if vp_model_box else box
            except Exception:
                continue
        sheets.append(Sheet(source="paperspace", bbox=bb, entities=list(ents),
                            layout_name=layout.name, method="layout",
                            viewport_model_bbox=vp_model_box))
    return sheets


# ---------------------------------------------------------------------------
# 分类
# ---------------------------------------------------------------------------

def classify_sheet(sheet: Sheet, doc: Any, file_name: str) -> Dict[str, Any]:
    texts, attribs, layers, blocks = extract_texts_and_attribs(sheet.entities, doc)
    sheet.texts = texts
    sheet.attribs = attribs
    sheet.layers = layers
    sheet.blocks = blocks
    sheet.entity_count = len(sheet.entities)
    result = classify_fields(
        texts=texts, layers=layers, blocks=blocks, attribs=attribs,
        layout_name=sheet.layout_name, file_name=file_name, source_label=sheet.method,
    )
    # 图纸的自有统计
    result["stats"] = {
        "entities": len(sheet.entities),
        "texts": len(texts),
        "layers": len(layers),
        "blocks": len(blocks),
    }
    result["layers_top"] = Counter(layers).most_common(8)
    result["bbox"] = [round(v, 2) for v in sheet.bbox]
    return result


# ---------------------------------------------------------------------------
# 导出 DXF
# ---------------------------------------------------------------------------

_INVALID_FS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def safe_filename(s: str, max_len: int = 90) -> str:
    s = _INVALID_FS.sub("_", s or "").strip(" ._")
    s = re.sub(r"\s+", "", s)
    return (s or "drawing")[:max_len]


def _format_name(template: str, seq: int, cls: Dict[str, Any]) -> str:
    vals = {
        "seq": f"{seq:02d}",
        "discipline": cls.get("discipline") or "未识别",
        "floor": cls.get("floor") or "未识别",
        "drawing_type": cls.get("drawing_type") or "未分类",
        "element": cls.get("element") or "",
        "title": cls.get("title") or "",
        "drawing_no": cls.get("drawing_no") or "",
        "building": cls.get("building") or "",
    }
    try:
        name = template.format(**vals)
    except Exception:
        name = "{seq}_{discipline}_{floor}_{drawing_type}".format(**vals)
    return safe_filename(name)


def _copy_doc_shell(src_doc: Any) -> Any:
    """创建目标文档：R2010、同单位、复制图层/线型/文字样式。"""
    newdoc = ezdxf.new("R2010")
    try:
        newdoc.header["$INSUNITS"] = int(src_doc.header.get("$INSUNITS", 4) or 4)
    except Exception:
        pass
    try:
        imp = Importer(src_doc, newdoc)
        for table in ("linetypes", "styles", "layers"):
            try:
                imp.import_table(table, "*")
            except Exception:
                pass
    except Exception:
        pass
    return newdoc


def export_sheet_dxf(doc: Any, sheet: Sheet, out_path: Path) -> Tuple[bool, str]:
    try:
        newdoc = _copy_doc_shell(doc)
        imp = Importer(doc, newdoc)
        target = newdoc.modelspace()
        # 补齐实体引用的图层，避免导出文件审计告警
        for e in sheet.entities:
            try:
                lname = e.dxf.get("layer", "0") or "0"
                if lname not in newdoc.layers:
                    newdoc.layers.add(lname)
            except Exception:
                pass
        copied = 0
        for e in sheet.entities:
            if e.dxftype() == "VIEWPORT":
                continue  # 视口只在布局里有效，导出为模型空间 DXF 时跳过
            try:
                imp.import_entity(e, target)
                copied += 1
            except Exception:
                continue
        # 布局图纸：把视口范围内的模型空间实体也复制进来
        if sheet.source == "paperspace" and sheet.viewport_model_bbox:
            vb = sheet.viewport_model_bbox
            for e in doc.modelspace():
                b = entity_bbox(e)
                if b is None:
                    continue
                if _point_in_box(_box_center(b), vb) or _coverage(vb, b) >= 0.5:
                    try:
                        imp.import_entity(e, target)
                        copied += 1
                    except Exception:
                        continue
        imp.finalize()
        core = newdoc
        try:
            core.audit()
        except Exception:
            pass
        out_path.parent.mkdir(parents=True, exist_ok=True)
        core.saveas(str(out_path))
        return True, f"已复制 {copied} 个实体"
    except Exception as ex:  # pragma: no cover
        return False, f"导出失败: {ex}"


# ---------------------------------------------------------------------------
# 报告输出
# ---------------------------------------------------------------------------

def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


CATALOG_COLUMNS = ["序号", "专业", "楼层", "图种", "构件", "图名", "图号", "比例", "楼号",
                   "置信度", "需复核", "来源", "图框X0", "图框Y0", "图框X1", "图框Y1",
                   "实体数", "输出文件"]


def write_catalog_csv(path: Path, sheets_meta: List[Dict[str, Any]]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CATALOG_COLUMNS)
        for s in sheets_meta:
            c = s["classification"]
            b = s["bbox"]
            w.writerow([
                s["sheet_id"], c["discipline"], c["floor"], c["drawing_type"], c["element"],
                c["title"], c["drawing_no"], c["scale"], c.get("building") or "",
                c["confidence"], "是" if c["needs_review"] else "否", s["method"],
                f"{b[0]:.1f}", f"{b[1]:.1f}", f"{b[2]:.1f}", f"{b[3]:.1f}",
                s["entity_count"], s.get("export_file", ""),
            ])


def write_report_md(path: Path, meta: Dict[str, Any], sheets_meta: List[Dict[str, Any]],
                    relations: Optional[Dict[str, Any]] = None) -> None:
    lines: List[str] = []
    lines.append(f"# CAD 图纸分割与识别报告 — {meta.get('file_name', '')}")
    lines.append("")
    lines.append(f"- 输入文件：`{meta.get('input_path', '')}`")
    lines.append(f"- 生成时间：{meta.get('generated_at', '')}")
    lines.append(f"- 工具版本：cad-drawing-segmenter v{meta.get('version', VERSION)}")
    lines.append(f"- 图纸总数：{len(sheets_meta)} 张（识别方式：{meta.get('method_summary', '')}）")
    low = [s for s in sheets_meta if s["classification"]["needs_review"]]
    lines.append(f"- 需人工复核：{len(low)} 张")
    lines.append("")

    # 汇总矩阵
    lines.append("## 一、分类汇总")
    lines.append("")
    lines.append("| 专业 | 楼层 | 张数 | 图种 |")
    lines.append("|---|---|---:|---|")
    counter: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for s in sheets_meta:
        c = s["classification"]
        counter.setdefault((c["discipline"], c["floor"]), []).append(s)
    for (disc, floor), group in sorted(counter.items(), key=lambda kv: (kv[0][0], floor_sort_value(kv[1][0]["classification"]["floor_key"]))):
        types = "、".join(f"{g['classification']['drawing_type']}×{1}" for g in group)
        # 合并同名
        tc = Counter(g["classification"]["drawing_type"] for g in group)
        types = "、".join(f"{k}×{v}" for k, v in tc.items())
        lines.append(f"| {disc} | {floor} | {len(group)} | {types} |")
    lines.append("")

    # 逐张明细
    lines.append("## 二、逐张明细与判定依据")
    lines.append("")
    for s in sheets_meta:
        c = s["classification"]
        flag = " ⚠️需复核" if c["needs_review"] else ""
        lines.append(f"### {s['sheet_id']:02d}. {c['title'] or ('（无图名）' + c['drawing_type'])}{flag}")
        lines.append("")
        lines.append(f"- **分类**：{c['discipline']} / {c['floor']} / {c['drawing_type']}（构件：{c['element']}）")
        lines.append(f"- **图号 / 比例 / 楼号**：{c['drawing_no'] or '—'} / {c['scale'] or '—'} / {c.get('building') or '—'}")
        lines.append(f"- **置信度**：{c['confidence']}　**来源**：{s['method']}　**实体数**：{s['entity_count']}")
        lines.append(f"- **图框范围**：X {s['bbox'][0]:.0f} ~ {s['bbox'][2]:.0f}，Y {s['bbox'][1]:.0f} ~ {s['bbox'][3]:.0f}")
        if s.get("export_file"):
            lines.append(f"- **导出文件**：`{s['export_file']}`")
        if c.get("conflicts"):
            lines.append(f"- **冲突/提示**：{'；'.join(c['conflicts'])}")
        lines.append("- **思考链**：")
        for r in c["reasoning"]:
            lines.append(f"  - {r}")
        if c.get("layers_top"):
            lines.append("- **主要图层**：" + "、".join(f"{n}({k})" for n, k in c["layers_top"][:6]))
        lines.append("")

    if low:
        lines.append("## 三、需人工复核清单")
        lines.append("")
        lines.append("| 序号 | 图名/图种 | 原因 |")
        lines.append("|---:|---|---|")
        for s in low:
            c = s["classification"]
            reason = "；".join(c["conflicts"]) or "置信度偏低"
            lines.append(f"| {s['sheet_id']} | {c['title'] or c['drawing_type']} | {reason} |")
        lines.append("")

    lines.append("## 四、口径提醒")
    lines.append("")
    lines.append("- 结构图中的“一层梁配筋图/一层板配筋图”通常表示**一层顶（即二层楼面标高）**的梁板，楼层命名以图纸原文为准，翻模/算量时请与楼层表核对。")
    lines.append("- 建施标高为建筑完成面标高，结施标高为结构面标高，二者可能相差装修层厚度（约 30~50mm）。")
    lines.append("- 本报告由规则引擎自动生成，低置信度图纸请结合原图人工确认后再用于翻模或算量。")
    lines.append("")
    if relations:
        by_sheet = {
            int(s["sheet_id"]): {
                "sheet_id": s["sheet_id"],
                "title": s["classification"].get("title") or "",
                "drawing_type": s["classification"].get("drawing_type") or "",
            }
            for s in sheets_meta
        }
        extra = cad_relations.render_markdown(relations, by_sheet=by_sheet)
        if extra:
            lines.extend(extra)
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# 单文件处理
# ---------------------------------------------------------------------------

def classify_and_maybe_export(doc: Any, input_path: Path, out_dir: Path, args: argparse.Namespace) -> Dict[str, Any]:
    file_name = input_path.name
    min_frame = args.min_frame_size
    paper_sheets = detect_paperspace_sheets(doc)
    model_sheets = detect_modelspace_sheets(doc, min_frame_size=min_frame, use_grid=not args.no_grid)
    # 如果文件使用了“布局(Paper Space)出图”，模型空间通常只是各视口共享的几何底稿：
    # 仅保留模型空间中带图框的独立图纸，避免把底稿误当成一张图纸。
    if paper_sheets:
        model_sheets = [s for s in model_sheets if s.method.startswith("frame:")]
    sheets = paper_sheets + model_sheets
    if not sheets:
        # 空文件兜底
        return {"file_name": file_name, "input_path": str(input_path), "sheets": [], "error": "未在模型空间/布局中发现任何实体"}

    sheets.sort(key=lambda s: (0 if s.source == "paperspace" else 1, -s.bbox[3], s.bbox[0]))

    overrides = _load_overrides(args.overrides) if getattr(args, "overrides", None) else []

    sheets_meta: List[Dict[str, Any]] = []
    rel_payload: List[Dict[str, Any]] = []
    seg_dir = out_dir / "segments"
    if not args.no_export:
        seg_dir.mkdir(parents=True, exist_ok=True)

    for idx, sh in enumerate(sheets, start=1):
        sh.sheet_id = idx
        cls = classify_sheet(sh, doc, file_name)
        # 人工覆盖
        if idx <= len(overrides) and isinstance(overrides[idx - 1], dict):
            ov = overrides[idx - 1]
            applied = []
            for key, field_name in (("discipline", "discipline"), ("floor", "floor"),
                                    ("drawing_type", "drawing_type"), ("element", "element"),
                                    ("title", "title"), ("drawing_no", "drawing_no")):
                if ov.get(key):
                    cls[field_name] = ov[key]
                    applied.append(f"{field_name}={ov[key]}")
            if applied:
                if ov.get("floor"):
                    cls["floor_key"] = ov["floor"]
                    cls["floor_sort"] = floor_sort_value(ov["floor"])
                cls["confidence"] = 1.0
                cls["needs_review"] = False
                cls["conflicts"] = []
                cls["reasoning"].append("⑦ 人工覆写：" + "，".join(applied) + "（overrides.json）")
        sh.classification = cls

        export_rel = ""
        if not args.no_export:
            base = _format_name(args.name_template, idx, cls)
            candidate = seg_dir / f"{base}.dxf"
            n = 1
            while candidate.exists():
                n += 1
                candidate = seg_dir / f"{base}_{n}.dxf"
            ok, msg = export_sheet_dxf(doc, sh, candidate)
            if ok:
                try:
                    export_rel = str(candidate.relative_to(out_dir))
                except Exception:
                    export_rel = str(candidate)
            else:
                cls["reasoning"].append(f"⑦ 导出失败：{msg}")
        sh.export_file = export_rel
        sheets_meta.append({
            "sheet_id": idx,
            "source": sh.source,
            "method": sh.method,
            "layout_name": sh.layout_name,
            "in_frame": sh.in_frame,
            "bbox": [round(v, 2) for v in sh.bbox],
            "entity_count": sh.entity_count,
            "text_count": len(sh.texts),
            "layers": sh.layers[:50],
            "blocks": sh.blocks[:50],
            "export_file": export_rel,
            "classification": cls,
        })
        rel_payload.append({
            "sheet_id": idx,
            "title": cls.get("title") or "",
            "discipline": cls.get("discipline") or "",
            "floor": cls.get("floor") or "",
            "floor_key": cls.get("floor_key") or "",
            "drawing_type": cls.get("drawing_type") or "",
            "drawing_type_code": cls.get("drawing_type_code") or "",
            "element": cls.get("element") or "",
            "drawing_no": cls.get("drawing_no") or "",
            "building": cls.get("building") or "",
            "texts": [{"text": t.text, "x": t.x, "y": t.y} for t in sh.texts],
            "layers": sh.layers[:50],
            "blocks": sh.blocks[:50],
        })

    methods = Counter(s["method"] for s in sheets_meta)
    meta = {
        "tool": "cad-drawing-segmenter",
        "version": VERSION,
        "generated_at": _now(),
        "file_name": file_name,
        "input_path": str(input_path),
        "dxf_version": doc.dxfversion,
        "insunits": int(doc.header.get("$INSUNITS", 0) or 0),
        "sheet_count": len(sheets_meta),
        "method_summary": "，".join(f"{k}×{v}" for k, v in methods.items()),
    }
    result = {"meta": meta, "sheets": sheets_meta}

    relations: Optional[Dict[str, Any]] = None
    if not getattr(args, "no_relations", False):
        relations = cad_relations.analyze_relations(rel_payload)
        result["relations"] = {
            "summary": relations["summary"],
            "links": relations["links"],
            "missing": relations["missing"],
            "consistency": relations["consistency"],
            "install": relations.get("install", {"summary": {}, "chains": []}),
        }

    # 写文件
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_filename(input_path.stem, 60)
    if relations is not None:
        rel_text = json.dumps(relations, ensure_ascii=False, indent=2)
        (out_dir / f"{stem}.relations.json").write_text(rel_text, encoding="utf-8")
        (out_dir / "relations.json").write_text(rel_text, encoding="utf-8")
    (out_dir / f"{stem}.result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_catalog_csv(out_dir / f"{stem}.catalog.csv", sheets_meta)
    write_report_md(out_dir / f"{stem}.report.md", meta, sheets_meta, relations=relations)
    # 同时写一份固定名称，方便脚本与 AI 直接读取
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_catalog_csv(out_dir / "catalog.csv", sheets_meta)
    write_report_md(out_dir / "report.md", meta, sheets_meta, relations=relations)
    return result


def _load_overrides(path: str) -> List[Dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("overrides", [])
        return data if isinstance(data, list) else []
    except Exception:
        return []


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="建筑 CAD 图纸分割 + 识别（专业/楼层/图种/构件），输出逐张 DXF、JSON、CSV、Markdown 报告",
    )
    p.add_argument("--input", "-i", required=True, help="输入 DXF/DWG 文件或目录")
    p.add_argument("--out", "-o", default="./cad_output", help="输出目录（默认 ./cad_output）")
    p.add_argument("--no-export", action="store_true", help="只分类不导出逐张 DXF")
    p.add_argument("--no-grid", action="store_true", help="找不到图框时不使用空白网格聚类兜底")
    p.add_argument("--min-frame-size", type=float, default=None,
                   help="图框最小边长（图纸单位，mm 图纸默认 5000；米制单位自动换算）")
    p.add_argument("--name-template", default="{seq:02d}_{discipline}_{floor}_{drawing_type}",
                   help="导出 DXF 文件名模板，可用字段：seq/discipline/floor/drawing_type/element/title/drawing_no")
    p.add_argument("--overrides", default=None, help="人工复核覆写 JSON：按 sheet 顺序给出 correction")
    p.add_argument("--no-relations", action="store_true",
                   help="不做跨图关联（系统图/大样图/平面图/剖面图）与剖面↔配筋一致性核对")
    p.add_argument("--quiet", action="store_true")
    return p


def _process_one(input_path: Path, out_root: Path, args: argparse.Namespace) -> Dict[str, Any]:
    path = input_path
    if path.suffix.lower() == ".dwg":
        if dwg_convert is None:
            return {"file_name": path.name, "input_path": str(path), "error": "缺少 dwg_convert 模块"}
        try:
            dxf_path = dwg_convert.convert_dwg_to_dxf(path, out_root / "_converted")
            if dxf_path is None:
                return {"file_name": path.name, "input_path": str(path),
                        "error": "未找到 DWG→DXF 转换器（ODA File Converter / LibreDWG dwg2dxf），请先安装或另存为 DXF"}
            path = dxf_path
        except Exception as ex:
            return {"file_name": path.name, "input_path": str(path), "error": f"DWG 转换失败: {ex}"}

    if path.suffix.lower() == ".pdf":
        try:
            import pdf_segmenter
            return pdf_segmenter.process_pdf(path, out_root, args)
        except Exception as ex:
            return {"file_name": path.name, "input_path": str(path), "error": f"PDF 处理失败: {ex}"}

    try:
        doc = ezdxf.readfile(str(path))
    except Exception as ex:
        return {"file_name": path.name, "input_path": str(path), "error": f"读取 DXF 失败: {ex}"}
    return classify_and_maybe_export(doc, input_path, out_root, args)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    inp = Path(args.input).expanduser()
    if not inp.exists():
        sys.stderr.write(f"输入不存在: {inp}\n")
        return 2
    out_root = Path(args.out).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)

    files: List[Path] = []
    if inp.is_dir():
        for ext in ("*.dxf", "*.DXF", "*.dwg", "*.DWG", "*.pdf", "*.PDF"):
            files.extend(sorted(inp.glob(ext)))
        files = list(dict.fromkeys(files))
    else:
        files = [inp]

    all_results = []
    for f in files:
        sub_out = out_root / safe_filename(f.stem, 60) if len(files) > 1 else out_root
        try:
            res = _process_one(f, sub_out, args)
        except Exception as ex:
            res = {"file_name": f.name, "input_path": str(f), "error": f"{ex}\n{traceback.format_exc(limit=3)}"}
        all_results.append(res)
        if not args.quiet:
            if res.get("error"):
                print(f"[×] {f.name}: {res['error']}")
            else:
                n = res.get("meta", {}).get("sheet_count", len(res.get("sheets", [])))
                flag = sum(1 for s in res.get("sheets", []) if s["classification"]["needs_review"])
                print(f"[√] {f.name}: {n} 张图纸，需复核 {flag} 张 → {sub_out}")
                for s in res.get("sheets", []):
                    c = s["classification"]
                    mark = " ⚠" if c["needs_review"] else ""
                    print(f"    {s['sheet_id']:02d}  {c['discipline']:<4} | {c['floor']:<8} | {c['drawing_type']:<22} | {c['title'] or '—'}  ({c['confidence']}){mark}")
                rel_sum = (res.get("relations") or {}).get("summary")
                if rel_sum:
                    cons = rel_sum.get("consistency", {})
                    print(f"    [关联] 链接 {rel_sum.get('link_total', 0)} 条（弱关联 {rel_sum.get('weak_links', 0)}）"
                          f"｜一致性核对：一致 {cons.get('pass', 0)} / 不一致 {cons.get('mismatch', 0)} / 待确认 {cons.get('unverified', 0)}"
                          f"｜缺口提示 {rel_sum.get('missing', 0)} 条")

    if len(files) > 1:
        summary = {
            "generated_at": _now(), "file_count": len(files),
            "files": [{"file_name": r.get("file_name"), "sheet_count": r.get("meta", {}).get("sheet_count", 0),
                       "error": r.get("error")} for r in all_results],
        }
        (out_root / "batch_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())