#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kb_bridge.py — 把 CAD 识图/知识库（SQLite + Markdown Wiki）接入 cad-building-modeler（v2.7.0）

定位：CAD Knowledge Base 类技能负责“看懂图”（DWG/DXF → 构件条目 + SQLite 知识库 + Markdown Wiki）；
本脚本负责把知识库里的构件条目无损转成 cad-building-modeler 可建模的 model_spec，
后续仍由 model_builder.py 做范围门控、建模、Revit IFC4 与广联达 GTJ/GQI 桥接。

用法：
  python3 kb_bridge.py --kb /path/to/kb_dir_or.sqlite --out ./kb_import
  python3 kb_bridge.py --handoff model_spec.json --out ./kb_import

支持输入：
  1) SQLite（.sqlite/.sqlite3/.db）：自动探查表/列，识别含构件类型/名称的表；
  2) 目录：自动寻找其中的 SQLite 文件，并读取 *.md Wiki 标题/摘要；
  3) JSON handoff：已是 model_spec 结构（storeys + elements）的文件，校验后透传。

诚实边界：
  - 只对“显式给出类别 + 显式几何/可由原文标注直接解析出的尺寸”生成构件；
  - 缺少坐标/轴线/端点/截面等关键几何的行不会编造，写入 unresolved 待人工或 AI 补全；
  - SQLite 的坐标/尺寸若整体为毫米（中位数 > 20 或坐标绝对值 > 200），自动换算为米并在报告中记录；
  - 输出不是算量结果，识别数量 ≠ 工程量。
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from model_schema import CATEGORY_MAP, DEFAULT_SETTINGS, VERSION, validate_model  # noqa: E402


def _nk(s: Any) -> str:
    """列名/键名归一化：小写，仅保留字母数字与汉字。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(s).strip().lower())


# ------------------------------ 列名别名 ------------------------------
CATEGORY_KEYS = ["category", "构件类型", "构件类别", "类别", "类型", "elementtype", "componenttype", "type", "kind", "class"]
NAME_KEYS = ["name", "构件名称", "构件名", "名称", "label", "code", "编号", "构件编号", "mark", "代号", "text", "标注"]
RAW_KEYS = ["raw_text", "annotation", "description", "desc", "content", "原文", "标注原文", "描述", "properties", "props", "attributes", "attrs", "meta", "metadata", "data", "payload"]
SHEET_KEYS = ["sheet", "sheet_name", "sheet_title", "drawing", "drawing_name", "drawing_no", "图名", "图纸", "图纸名称", "图号", "file", "filename", "source_file", "文件名", "来源"]
STOREY_KEYS = ["storey", "story", "floor", "floor_name", "storey_name", "level", "楼层", "层", "所在楼层"]
LAYER_KEYS = ["layer", "layer_name", "图层", "图层名"]
UNIT_KEYS = ["unit", "units", "单位"]
GEOM_BLOB_KEYS = ["geometry", "geom", "geometryjson", "properties", "props", "attributes", "attrs", "data", "metadata", "meta", "payload", "bbox", "boundingbox", "bounds"]
DIM_KEYS = ["width", "depth", "height", "thickness", "length", "b", "h", "d", "diameter", "dn", "截面宽", "截面高", "宽", "深", "高", "厚", "长度", "直径", "管径"]
COORD_KEYS = ["x", "y", "z", "x1", "y1", "z1", "x2", "y2", "z2", "minx", "miny", "maxx", "maxy", "maxz", "insertx", "inserty"]

# ------------------------------ 类别映射 ------------------------------
EXACT_CATEGORY = {
    "独立基础": "独立基础", "独基": "独立基础", "条形基础": "条形基础", "筏板基础": "筏板基础", "筏板": "筏板基础",
    "桩": "桩", "工程桩": "桩", "承台": "承台", "基础梁": "基础梁",
    "框架柱": "框架柱", "构造柱": "构造柱", "暗柱": "暗柱", "端柱": "端柱",
    "框架梁": "框架梁", "屋面框架梁": "屋面框架梁", "非框架梁": "非框架梁", "连梁": "连梁", "圈梁": "圈梁", "过梁": "过梁",
    "现浇板": "现浇板", "悬挑板": "悬挑板", "楼梯": "楼梯",
    "剪力墙": "剪力墙", "砌体墙": "砌体墙", "门": "门", "窗": "窗",
    "给水管道": "给水管道", "给水管": "给水管道", "排水管道": "排水管道", "排水管": "排水管道",
    "消防管道": "消防管道", "消防管": "消防管道", "空调水管道": "空调水管道", "空调水管": "空调水管道",
    "空调风管": "空调风管", "防排烟风管": "防排烟风管", "通风风管": "通风风管",
    "电缆桥架": "电缆桥架", "桥架": "电缆桥架", "电气配管": "电气配管", "配管": "电气配管",
    "给水设备": "给水设备", "消防设备": "消防设备", "配电箱": "配电箱", "弱电设备": "弱电设备",
    "消防电设备": "消防电设备", "暖通设备": "暖通设备", "阀门": "阀门",
    # 英文常见
    "column": "框架柱", "beam": "框架梁", "slab": "现浇板", "wall": "剪力墙", "stair": "楼梯",
    "door": "门", "window": "窗", "footing": "独立基础", "pile": "桩", "pilecap": "承台",
    "pipe": None, "duct": None, "conduit": "电气配管", "cabletray": "电缆桥架", "valve": "阀门",
}
SUBCATEGORY_HINTS = [
    ("独立基础", ["独立基础", "独基"]), ("条形基础", ["条形基础", "条基"]), ("筏板基础", ["筏板基础", "筏板"]),
    ("承台", ["承台"]), ("桩", ["预制桩", "灌注桩", "桩"]), ("基础梁", ["基础梁", "基础连梁"]),
    ("暗柱", ["暗柱", "约束边缘构件"]), ("端柱", ["端柱"]), ("构造柱", ["构造柱"]),
    ("屋面框架梁", ["屋面框架梁", "屋面梁"]), ("连梁", ["连梁"]), ("圈梁", ["圈梁"]), ("过梁", ["过梁"]),
    ("非框架梁", ["非框架梁", "次梁"]), ("框架梁", ["框架梁"]), ("框架柱", ["框架柱"]),
    ("悬挑板", ["悬挑板", "挑板"]), ("现浇板", ["现浇板", "楼板"]), ("楼梯", ["楼梯"]),
    ("砌体墙", ["砌体墙", "填充墙", "加气块"]), ("剪力墙", ["剪力墙"]),
    ("给水管道", ["给水管道", "给水管", "给水"]), ("排水管道", ["排水管道", "排水管", "排水"]),
    ("消防管道", ["消防管道", "消防水", "喷淋"]), ("空调水管道", ["空调水管道", "空调水"]),
    ("防排烟风管", ["防排烟风管", "防排烟", "排烟风管"]), ("空调风管", ["空调风管", "空调风"]),
    ("通风风管", ["通风风管", "通风"]), ("风管", ["风管"]),
    ("电缆桥架", ["电缆桥架", "桥架"]), ("电气配管", ["电气配管", "配管"]),
    ("配电箱", ["配电箱"]), ("消防电设备", ["消防电设备", "火灾报警"]), ("弱电设备", ["弱电设备"]),
    ("暖通设备", ["暖通设备", "空调设备"]), ("给水设备", ["给水设备", "水泵"]),
    ("消防设备", ["消防设备"]), ("设备", ["设备"]), ("阀门", ["阀门", "阀件"]),
    ("门", ["防火门", "入户门", "门"]), ("窗", ["铝合金窗", "塑钢窗", "窗"]),
]


def _map_category(cat_raw: Any, name: str, raw: str) -> Optional[str]:
    """保守映射到 model_schema.CATEGORY_MAP；无法确定返回 None。"""
    c = str(cat_raw or "").strip()
    n = str(name or "").strip()
    r = str(raw or "").strip()
    nu = n.upper()
    # 1) 编号前缀（最可靠）
    if re.match(r"^(WKL|KL|JCL|LL|QL|GL|L)\d", nu):
        pre = re.match(r"^(WKL|KL|JCL|LL|QL|GL|L)", nu).group(1)
        return {"WKL": "屋面框架梁", "KL": "框架梁", "JCL": "基础梁", "LL": "连梁",
                "QL": "圈梁", "GL": "过梁", "L": "非框架梁"}[pre]
    if re.match(r"^(KZZ|KZ|GYZ|GBZ|YBZ|GHJ|ZJZ|AZZ|AZ|DZ|GZ)\d", nu):
        pre = re.match(r"^(KZZ|KZ|GYZ|GBZ|YBZ|GHJ|ZJZ|AZZ|AZ|DZ|GZ)", nu).group(1)
        return {"KZ": "框架柱", "KZZ": "框架柱", "GZ": "构造柱", "AZ": "暗柱", "AZZ": "暗柱",
                "GYZ": "暗柱", "GBZ": "暗柱", "YBZ": "暗柱", "GHJ": "暗柱", "ZJZ": "暗柱", "DZ": "端柱"}[pre]
    if re.match(r"^(MQ|Q)\d", nu):
        return "砌体墙" if nu.startswith("MQ") else "剪力墙"
    if re.match(r"^(FM|M)\d", nu):
        return "门"
    if re.match(r"^(C|LC)\d", nu):
        return "窗"
    if re.match(r"^(DJ|TJ|FB|CT|JCT|FJ)\d", nu):
        return {"DJ": "独立基础", "TJ": "条形基础", "FB": "筏板基础", "CT": "承台", "JCT": "承台", "FJ": "独立基础"}[
            re.match(r"^(DJ|TJ|FB|CT|JCT|FJ)", nu).group(1)]
    # 2) 类别列精确匹配（允许“柱（框架柱）”这类包含）
    nk = _nk(c)
    if nk in EXACT_CATEGORY and EXACT_CATEGORY[nk]:
        return EXACT_CATEGORY[nk]
    if c in CATEGORY_MAP:
        return c
    # 3) 类别 + 原文中的关键词（按更具体的词优先）
    combined = f"{c} {r}"
    for target, hints in SUBCATEGORY_HINTS:
        for h in hints:
            if h in combined:
                if target == "风管":
                    return None  # 泛称“风管”系统不明确，不硬猜
                if target == "设备":
                    return "其他"
                return target
    return None


# ------------------------------ 基础解析 ------------------------------
def _num(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _pick(row: Dict[str, Any], aliases: Iterable[str]) -> Any:
    for a in aliases:
        k = _nk(a)
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def _json_maybe(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in "[{":
            try:
                return json.loads(s)
            except Exception:
                return None
    return None


def _flatten_blob(data: Any) -> Dict[str, Any]:
    """把 geometry/properties JSON 摊平成 {归一化键: 值}，只收标量/坐标列表。"""
    out: Dict[str, Any] = {}
    if not isinstance(data, dict):
        return out
    for k, v in data.items():
        nk = _nk(k)
        if isinstance(v, dict):
            if nk in {"geometry", "geom", "bbox", "boundingbox", "bounds"}:
                out.update(_flatten_blob(v))
            elif nk in {"properties", "props", "attributes", "attrs", "data", "metadata"}:
                for kk, vv in v.items():
                    if isinstance(vv, (str, int, float)) or (isinstance(vv, list) and len(vv) <= 8):
                        out.setdefault(_nk(kk), vv)
        elif isinstance(v, list):
            out.setdefault(nk, v)
        elif isinstance(v, (str, int, float)) and not isinstance(v, bool):
            out.setdefault(nk, v)
    return out


def _extract_raw_geom(row: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """返回 (原始几何键值, 来源优先级分数)。直接列优先，JSON 补充。"""
    g: Dict[str, Any] = {}
    score = 0
    for k in GEOM_BLOB_KEYS:
        nk = _nk(k)
        if nk in row:
            blob = _json_maybe(row[nk])
            if isinstance(blob, dict):
                flat = _flatten_blob(blob)
                for kk, vv in flat.items():
                    g.setdefault(kk, vv)
                if flat:
                    score += 2
    # 直接列
    direct_keys = COORD_KEYS + DIM_KEYS + ["xaxis", "yaxis", "startx", "starty", "endx", "endy", "angle", "angle_deg",
                                           "elevation", "elev", "bottomz", "basez", "sillheight", "insertionx", "insertiony"]
    for k in direct_keys:
        nk = _nk(k)
        if nk in row and row[nk] not in (None, ""):
            g.setdefault(nk, row[nk])
            if _num(row[nk]) is not None:
                score += 1
    # bbox 列表 [minx, miny, maxx, maxy]
    for k in ("bbox", "boundingbox", "bounds"):
        v = g.get(k)
        if isinstance(v, str):
            v = _json_maybe(v)
        if isinstance(v, list) and len(v) >= 4 and all(_num(x) is not None for x in v[:4]):
            vals = [_num(x) for x in v[:4]]
            g.setdefault("minx", vals[0]); g.setdefault("miny", vals[1])
            g.setdefault("maxx", vals[2]); g.setdefault("maxy", vals[3])
            score += 2
    return g, score


def _parse_text_dims(text: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """从标注原文解析 mm 尺寸：(width, depth_or_height, third)。"""
    m = re.search(r"(\d{2,4})\s*[×xX*]\s*(\d{2,4})(?:\s*[×xX*]\s*(\d{2,4}))?", text or "")
    if not m:
        return None, None, None
    vals = [float(x) if x else None for x in m.groups()]
    return vals[0], vals[1], vals[2]


def _parse_h(text: str) -> Optional[float]:
    m = re.search(r"(?:板厚|厚|h)\s*[=：:]?\s*(\d{2,4})", text or "", re.I)
    return float(m.group(1)) if m else None


def _parse_dn(text: str) -> Optional[float]:
    m = re.search(r"(?:DN|dn|D|d)\s*[=：:]?\s*(\d{2,4})", text or "")
    return float(m.group(1)) if m else None


def _parse_length(text: str) -> Optional[float]:
    m = re.search(r"(?:L|长)\s*[=：:]?\s*(\d{3,6})", text or "", re.I)
    return float(m.group(1)) if m else None


def _norm_storey(v: Any) -> str:
    s = str(v or "").strip()
    if not s:
        return "F1"
    if re.fullmatch(r"(基础层?|base|b1|bf)", s, re.I):
        return "BASE"
    m = re.fullmatch(r"(?:F|B|L)?\s*0*(\d+)\s*(?:层|F)?", s, re.I)
    if m:
        return f"F{int(m.group(1))}"
    cn = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}
    m = re.fullmatch(r"([一二三四五六七八九十]+)\s*层", s)
    if m and m.group(1) in cn:
        return f"F{cn[m.group(1)]}"
    return s


def _storey_sort_key(sid: str) -> Tuple[int, int, str]:
    if sid.upper() == "BASE":
        return (0, 0, sid)
    m = re.fullmatch(r"F(\d+)", sid, re.I)
    if m:
        return (1, int(m.group(1)), sid)
    return (2, 0, sid)


# ------------------------------ SQLite 探查 ------------------------------
def _open_sqlite(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{quote(str(path.resolve()))}?mode=ro", uri=True)


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _inspect_sqlite(path: Path) -> Dict[str, Any]:
    conn = _open_sqlite(path)
    conn.row_factory = sqlite3.Row
    tables: List[Dict[str, Any]] = []
    try:
        objs = conn.execute(
            "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name"
        ).fetchall()
        seen_tables = set()
        for obj in objs:
            tname, ttype = obj["name"], obj["type"]
            if ttype == "view" and tname in seen_tables:
                continue
            try:
                cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({_quote_ident(tname)})").fetchall()]
                rows = [dict(r) for r in conn.execute(f"SELECT * FROM {_quote_ident(tname)}").fetchall()]
            except sqlite3.Error:
                continue
            if ttype == "table":
                seen_tables.add(tname)
            norm_rows = [{_nk(k): v for k, v in r.items()} for r in rows]
            tables.append({"name": tname, "type": ttype, "columns": cols, "rows": rows, "norm_rows": norm_rows})
    finally:
        conn.close()
    return {"path": str(path), "tables": tables}


def _is_element_table(table: Dict[str, Any]) -> bool:
    if not table["rows"]:
        return False
    cols = {_nk(c) for c in table["columns"]}
    name_hit = any(_nk(a) in cols for a in (CATEGORY_KEYS + NAME_KEYS))
    geom_hit = sum(1 for c in cols if c in {_nk(x) for x in COORD_KEYS + DIM_KEYS})
    blob_hit = any(_nk(a) in cols for a in ("geometry", "geom", "bbox", "boundingbox"))
    tname = table["name"].lower()
    if re.search(r"(sheet|layer|drawing|project|version|wiki|meta|config|setting|log|file|dimensionstyle|style|block|annotation|text)", tname):
        return False
    if name_hit and (geom_hit >= 2 or blob_hit):
        return True
    if name_hit and any(w in tname for w in ("element", "component", "member", "构件", "entity", "object", "item")):
        return True
    return False


def _compact_row(row: Dict[str, Any], n: int = 300) -> Dict[str, Any]:
    out = {}
    for k, v in row.items():
        if isinstance(v, (bytes, bytearray)):
            out[k] = f"<bytes:{len(v)}>"
        else:
            s = str(v) if not isinstance(v, (int, float, type(None))) else v
            out[k] = (s[:n] + "…") if isinstance(s, str) and len(s) > n else s
    return out


# ------------------------------ 构件构建 ------------------------------
def _geom_scale(raw_values: List[Optional[float]], default: float) -> float:
    vals = [abs(v) for v in raw_values if v is not None and abs(v) > 0]
    if not vals:
        return default
    vals.sort()
    med = vals[len(vals) // 2]
    return 0.001 if med > 20.0 else 1.0


def _f(g: Dict[str, Any], *keys: str) -> Optional[float]:
    for k in keys:
        if k in g:
            n = _num(g[k])
            if n is not None:
                return n
    return None


def _build_element(raw_g: Dict[str, Any], geom_scale: float, coord_scale: float,
                   category: str, name: str, raw_text: str, storey: str, storey_height: float,
                   base: Dict[str, Any], eid: str, assumptions: List[str]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """返回 (element, 失败原因)。只接受显式几何；不编造缺失的关键几何。"""
    kind = CATEGORY_MAP[category]["kind"]
    g: Dict[str, Any] = {}
    def z_m(v: Optional[float]) -> Optional[float]:
        """标高/竖向坐标：绝对值 > 200 视为毫米，否则视为米（同一表可混用 mm 平面 + m 标高）。"""
        return None if v is None else (v * 0.001 if abs(v) > 200 else v)

    x, y, z = _f(raw_g, "x", "insertx", "insertionx"), _f(raw_g, "y", "inserty", "insertiony"), z_m(_f(raw_g, "z", "basez"))
    x1, y1, z1 = _f(raw_g, "x1", "startx"), _f(raw_g, "y1", "starty"), z_m(_f(raw_g, "z1"))
    x2, y2, z2 = _f(raw_g, "x2", "endx"), _f(raw_g, "y2", "endy"), z_m(_f(raw_g, "z2"))
    minx, miny, maxx, maxy = _f(raw_g, "minx"), _f(raw_g, "miny"), _f(raw_g, "maxx"), _f(raw_g, "maxy")
    if x is None and minx is not None:
        x = minx
    if y is None and miny is not None:
        y = miny
    w_raw = _f(raw_g, "width", "b", "截面宽", "宽")
    d_raw = _f(raw_g, "depth", "d", "深")
    h_raw = _f(raw_g, "height", "h", "高")
    t_raw = _f(raw_g, "thickness", "厚")
    len_raw = _f(raw_g, "length", "长度")
    dia_raw = _f(raw_g, "diameter", "dn", "管径", "直径")

    tw, td, _t3 = _parse_text_dims(raw_text)
    text_h = _parse_h(raw_text)
    text_dn = _parse_dn(raw_text)
    text_len = _parse_length(raw_text)

    def dim_m(v_mm: Optional[float], direct_raw: Optional[float], text_mm: Optional[float]) -> Optional[float]:
        if direct_raw is not None:
            return direct_raw * geom_scale
        if text_mm is not None:
            return text_mm / 1000.0
        return v_mm

    if kind in {"column", "footing", "equipment", "valve"}:
        if x is None or y is None:
            return None, "missing_xy"
        w = dim_m(tw / 1000.0 if tw else None, w_raw, tw)
        d = dim_m(td / 1000.0 if td else None, d_raw, td)
        h = dim_m(None, h_raw, None)
        if kind == "column":
            if w is None or d is None:
                return None, "missing_section"
            if h is None:
                h = storey_height
                assumptions.append(f"{eid}: 柱高按所在楼层默认层高 {storey_height:.2f}m")
        elif kind == "footing":
            if w is None or d is None or h is None:
                return None, "missing_dimensions"
        elif kind == "equipment":
            if w is None or d is None or h is None:
                return None, "missing_dimensions"
        else:  # valve
            w = w or (dia_raw * (0.001 if dia_raw and dia_raw > 20 else 1.0) if dia_raw else None)
            if w is None:
                return None, "missing_valve_size"
            d, h = d or w, h or w
        g = {"x": (x) * coord_scale, "y": (y) * coord_scale, "z": (z or 0.0),
             "width": w, "depth": d, "height": h}
        if kind == "valve":
            g["diameter_mm"] = dia_raw if dia_raw and dia_raw > 20 else (dia_raw * 1000.0 if dia_raw else None)

    elif kind in {"pile", "pile_cap"}:
        if kind == "pile":
            if x is None or y is None:
                return None, "missing_xy"
            dia = dia_raw if dia_raw is not None else tw
            if dia is None or dia <= 0:
                return None, "missing_pile_diameter"
            if dia <= 2:  # 米 → 毫米
                dia *= 1000.0
            h = dim_m(None, h_raw, None)
            if h is None and text_len:
                h = text_len / 1000.0
            if h is None:
                return None, "missing_pile_length"
            g = {"x": x * coord_scale, "y": y * coord_scale, "z": (z or 0.0),
                 "diameter": dia / 1000.0, "width": dia / 1000.0, "depth": dia / 1000.0, "height": h}
        else:
            if x is None or y is None:
                return None, "missing_xy"
            w = dim_m(None, w_raw, tw)
            d = dim_m(None, d_raw, td)
            h = dim_m(None, h_raw, None)
            if w is None or d is None or h is None:
                return None, "missing_dimensions"
            g = {"x": x * coord_scale, "y": y * coord_scale, "z": (z or 0.0),
                 "width": w, "depth": d, "height": h}

    elif kind in {"beam", "pipe", "duct", "cable_tray", "conduit"}:
        if any(v is None for v in (x1, y1, x2, y2)):
            # 允许 x,y + length + angle 生成终点
            ang = _f(raw_g, "angle", "angledeg")
            L = None if len_raw is None else len_raw * geom_scale
            if L is None and text_len:
                L = text_len / 1000.0
            if x is not None and y is not None and L is not None and ang is not None:
                import math
                rad = math.radians(ang)
                x1, y1 = x, y
                x2, y2 = x + math.cos(rad) * L, y + math.sin(rad) * L
            else:
                return None, "missing_endpoints"
        zz1, zz2 = z1, z2
        if zz1 is None and z is not None:
            zz1 = z
        if zz1 is None:
            zz1 = z_m(_f(raw_g, "elevation", "elev", "bottomz", "basez")) or 0.0
        if zz2 is None:
            zz2 = zz1
        base_g = {"x1": x1 * coord_scale, "y1": y1 * coord_scale, "z1": zz1,
                  "x2": x2 * coord_scale, "y2": y2 * coord_scale, "z2": zz2}
        if kind == "beam":
            w = dim_m(None, w_raw, tw)
            h = dim_m(None, h_raw, td)
            if w is None or h is None:
                return None, "missing_section"
            base_g.update({"width": w, "height": h})
        elif kind == "pipe":
            dia = dia_raw if dia_raw is not None else text_dn
            if dia is None:
                return None, "missing_diameter"
            if dia <= 2:
                dia *= 1000.0
            base_g["diameter_mm"] = dia
        elif kind == "duct":
            w = dim_m(None, w_raw, tw)
            h = dim_m(None, h_raw, td)
            if w is None or h is None:
                return None, "missing_section"
            base_g.update({"width_mm": w * 1000.0, "height_mm": h * 1000.0})
        elif kind == "cable_tray":
            w = dim_m(None, w_raw, tw)
            h = dim_m(None, h_raw, td)
            if w is None:
                return None, "missing_tray_width"
            base_g.update({"width_mm": w * 1000.0, "height_mm": (h * 1000.0) if h is not None else 100.0})
            if h is None:
                assumptions.append(f"{eid}: 桥架高度缺省按 100mm")
        else:  # conduit
            dia = dia_raw if dia_raw is not None else text_dn
            if dia is None:
                return None, "missing_diameter"
            if dia <= 2:
                dia *= 1000.0
            base_g["diameter_mm"] = dia
        g = base_g

    elif kind == "wall":
        if any(v is None for v in (x1, y1, x2, y2)):
            return None, "missing_endpoints"
        th = dim_m(None, w_raw, tw)
        h = dim_m(None, h_raw, None)
        if th is None:
            # 原文 "Q1 200 剪力墙 ..." 的 200（不是 × 连接）
            m = re.search(r"\b(\d{2,3})\b", raw_text or "")
            if m and 50 <= int(m.group(1)) <= 600:
                th = int(m.group(1)) / 1000.0
        if th is None:
            return None, "missing_wall_thickness"
        if h is None:
            h = storey_height
            assumptions.append(f"{eid}: 墙高按所在楼层默认层高 {storey_height:.2f}m")
        zz1 = z1 if z1 is not None else (z_m(_f(raw_g, "elevation", "elev", "bottomz", "basez")) or 0.0)
        zz2 = z2 if z2 is not None else zz1 + h
        g = {"x1": x1 * coord_scale, "y1": y1 * coord_scale, "z1": zz1,
             "x2": x2 * coord_scale, "y2": y2 * coord_scale, "z2": zz2,
             "thickness": th, "height": h, "bottom_z": zz1}

    elif kind in {"slab", "stair"}:
        if x is None or y is None:
            return None, "missing_xy"
        w = dim_m(None, w_raw, tw)
        d = dim_m(None, d_raw, td)
        if kind == "slab":
            if w is None and maxx is not None and minx is not None:
                w = (maxx - minx) * coord_scale
            if d is None and maxy is not None and miny is not None:
                d = (maxy - miny) * coord_scale
        if w is None or d is None:
            return None, "missing_xy_extent"
        th_m = dim_m(None, t_raw, text_h)
        if th_m is None:
            th_m = 0.12 if kind == "slab" else 0.15
            assumptions.append(f"{eid}: {'板厚' if kind == 'slab' else '楼梯厚度'}缺省按 {th_m:.2f}m")
        g = {"x": x * coord_scale, "y": y * coord_scale, "z": (z or 0.0),
             "width": w, "depth": d, "thickness": th_m}

    elif kind in {"door", "window"}:
        if x is None or y is None:
            return None, "missing_xy"
        w = dim_m(None, w_raw, tw)
        h = dim_m(None, h_raw, td)
        # 门窗编号 M1021 / C1518 兜底
        m = re.match(r"^(?:FM|M|C|LC)(\d{2})(\d{2})", str(name).upper())
        if m:
            w = w or int(m.group(1)) / 10.0
            h = h or int(m.group(2)) / 10.0
        if w is None or h is None:
            return None, "missing_opening_size"
        g = {"x": x * coord_scale, "y": y * coord_scale, "z": (z or 0.0),
             "width": w, "height": h, "angle_deg": _f(raw_g, "angle", "angledeg") or 0.0}
        if kind == "window":
            g["sill_height"] = _f(raw_g, "sillheight") or 0.9
    else:
        return None, f"unsupported_kind:{kind}"

    # 清理 None
    g = {k: v for k, v in g.items() if v is not None}
    el = {
        "id": eid,
        "category": category,
        "name": name or eid,
        "storey": storey,
        "geometry": g,
        "confidence": 0.85 if raw_g else 0.75,
        "source": dict(base, raw_text=(raw_text or "")[:400], kb_category=category),
    }
    return el, None


# ------------------------------ 主流程 ------------------------------
def _read_wiki(paths: List[Path], max_bytes: int = 400_000) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    used = 0
    for p in paths:
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        used += len(txt.encode("utf-8", errors="ignore"))
        if used > max_bytes:
            break
        headings = [re.sub(r"^#+\s*", "", ln).strip() for ln in txt.splitlines() if re.match(r"^#{1,4}\s+", ln)]
        first_para = ""
        for ln in txt.splitlines():
            s = ln.strip()
            if s and not s.startswith("#") and not s.startswith("```") and len(s) > 12:
                first_para = s[:240]
                break
        out.append({"file": p.name, "headings": headings[:30], "snippet": first_para, "chars": len(txt)})
    return out


def _make_storeys(storeys_seen: List[str], storey_meta: Optional[Dict[str, Tuple[float, float]]] = None) -> Tuple[List[Dict[str, Any]], bool]:
    ids = sorted(set(storeys_seen or ["F1"]), key=_storey_sort_key)
    assumed = False
    defs: List[Dict[str, Any]] = []
    z = 0.0
    prev_height = 3.6
    for sid in ids:
        if storey_meta and sid in storey_meta:
            elev, h = storey_meta[sid]
            m = re.fullmatch(r"F(\d+)", sid)
            sname = "基础层" if sid == "BASE" else (f"{m.group(1)}层" if m else sid)
            defs.append({"id": sid, "name": sname, "elevation": elev, "height": h})
            z = elev + h
            prev_height = h
            continue
        assumed = True
        if sid == "BASE":
            h = 1.8
            defs.append({"id": "BASE", "name": "基础层", "elevation": -h, "height": h})
            z = 0.0
        else:
            m = re.fullmatch(r"F(\d+)", sid)
            name = f"{m.group(1)}层" if m else sid
            defs.append({"id": sid, "name": name, "elevation": round(z, 6), "height": prev_height})
            z += prev_height
    return defs, assumed


def _write_outputs(out: Path, spec: Dict[str, Any], digest: Dict[str, Any], comprehension: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "knowledge_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "kb_digest.json").write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "comprehension.md").write_text(comprehension, encoding="utf-8")
    (out / "elements.json").write_text(json.dumps(spec.get("elements", []), ensure_ascii=False, indent=2), encoding="utf-8")


def _render_comprehension(digest: Dict[str, Any], spec: Optional[Dict[str, Any]] = None) -> str:
    L: List[str] = []
    L += ["# CAD 识图知识库理解底稿（cad-building-modeler kb_bridge）", "",
          f"> 工具：kb_bridge v{VERSION}｜生成日期：{digest.get('generated_at', '')}｜来源：{digest.get('source', {}).get('path', '')}", "",
          "## 一、识图概况", ""]
    s = digest.get("summary", {})
    L += [f"- 数据源类型：{digest.get('source', {}).get('type')}",
          f"- 扫描数据表：{len(digest.get('tables', []))} 个；候选构件表：{', '.join(digest.get('candidate_tables', [])) or '无'}",
          f"- 候选构件行：{s.get('candidate_rows', 0)} 行；成功映射为可建模构件：**{s.get('mapped_elements', 0)}** 个；待补全：**{s.get('unresolved_rows', 0)}** 行",
          f"- 楼层：{'、'.join(x['id'] for x in (spec or {}).get('storeys', [])) or '无'}",
          f"- 图纸/来源数：{len(digest.get('sheets', []))}；图层数：{len(digest.get('layers', []))}；Wiki 文件：{len(digest.get('wiki_files', []))} 个", ""]
    cats = digest.get("categories", {})
    if cats:
        L += ["## 二、已识别构件类别", "", "| 构件类别 | 数量 |", "|---|---:|"]
        for k, v in sorted(cats.items(), key=lambda kv: (-kv[1], kv[0])):
            L.append(f"| {k} | {v} |")
        L.append("")
    sheets = digest.get("sheets", [])
    if sheets:
        L += ["## 三、图纸/文件线索", ""]
        for sh in sheets[:60]:
            L.append(f"- {sh}")
        if len(sheets) > 60:
            L.append(f"- ……其余 {len(sheets) - 60} 个")
        L.append("")
    wiki = digest.get("wiki_files", [])
    if wiki:
        L += ["## 四、Markdown Wiki 索引", ""]
        for w in wiki:
            L.append(f"- **{w['file']}**（{w['chars']} 字）")
            if w.get("headings"):
                L.append("  - 标题：" + " / ".join(w["headings"][:10]))
            if w.get("snippet"):
                L.append(f"  - 摘要：{w['snippet']}")
        L.append("")
    unresolved = digest.get("unresolved_samples", [])
    if unresolved:
        L += ["## 五、待补全 / 未拦截记录（不编造几何）", "",
              "以下记录未进入模型，原因见 `reason`；可由人工或 AI 按 `handoff` 格式补全后重新导入。", "",
              "| 序号 | 来源表 | 类别原文 | 名称/标注 | 楼层 | 原因 |", "|---:|---|---|---|---|---|"]
        for i, u in enumerate(unresolved[:40], 1):
            L.append(f"| {i} | {u.get('table', '')} | {u.get('kb_category', '') or '—'} | {str(u.get('name', ''))[:40]} | {u.get('storey', '')} | {u.get('reason', '')} |")
        L.append("")
    if digest.get("warnings"):
        L += ["## 六、假设与注意事项", ""] + [f"- {w}" for w in digest["warnings"]] + [""]
    L += ["## 七、如何接到建模", "",
          "```bash",
          "python3 kb_bridge.py --kb <知识库目录或.sqlite> --out ./kb_import",
          "python3 model_builder.py --spec ./kb_import/knowledge_spec.json --out ./building_out",
          "```", "",
          "- 桥接只接受**显式几何**；缺少坐标/端点/截面/直径的记录不会被猜尺寸，而是保留在 `kb_digest.json` 的 `unresolved_samples` 供补全；",
          "- 生成 `model.json` 后仍走 `model_builder.py` 的范围门控、构件分类、Revit IFC4 与 GTJ/GQI 桥接；",
          "- 识别数量与模型构件数不等于工程量，最终算量以 GTJ/GQI 内置规则与江西省2024清单/2017定额复核为准。", ""]
    return "\n".join(L)


def ingest_sqlite(sqlite_path: Path, wiki_files: List[Path], out_dir: Path, project: Optional[str] = None) -> Dict[str, Any]:
    info = _inspect_sqlite(sqlite_path)
    tables = info["tables"]
    digest_tables: List[Dict[str, Any]] = []
    candidate_tables: List[str] = []
    candidate_rows: List[Tuple[str, int, Dict[str, Any], Dict[str, Any]]] = []

    for t in tables:
        is_cand = _is_element_table(t)
        digest_tables.append({"name": t["name"], "type": t["type"], "columns": t["columns"],
                              "row_count": len(t["rows"]), "element_table": is_cand,
                              "sample": [_compact_row(r, 160) for r in t["rows"][:3]]})
        if is_cand:
            candidate_tables.append(t["name"])
            for idx, (raw_row, norm_row) in enumerate(zip(t["rows"], t["norm_rows"]), 1):
                raw_g, gscore = _extract_raw_geom(norm_row)
                candidate_rows.append((t["name"], idx, raw_row, {"norm": norm_row, "geom": raw_g, "gscore": gscore}))

    # 单位尺度按表统计
    coord_scale_by_table: Dict[str, float] = {}
    geom_scale_by_table: Dict[str, float] = {}
    by_table: Dict[str, List[Dict[str, Any]]] = {}
    for tname, idx, raw_row, payload in candidate_rows:
        by_table.setdefault(tname, []).append(payload)
    for tname, plist in by_table.items():
        coord_vals: List[Optional[float]] = []
        dim_vals: List[Optional[float]] = []
        for p in plist:
            g = p["geom"]
            for k in COORD_KEYS:
                if k in g:
                    coord_vals.append(_num(g[k]))
            for k in ("width", "depth", "height", "thickness", "length", "b", "h", "d"):
                if k in g:
                    dim_vals.append(_num(g[k]))
        coord_scale_by_table[tname] = 0.001 if (coord_vals and max([abs(x) for x in coord_vals if x is not None] or [0]) > 200) else 1.0
        geom_scale_by_table[tname] = _geom_scale(dim_vals, 1.0)

    # 行级构建
    elements: List[Dict[str, Any]] = []
    unresolved: List[Dict[str, Any]] = []
    assumptions: List[str] = []
    storeys_seen: List[str] = []
    sheets: List[str] = []
    layers: List[str] = []
    categories: Dict[str, int] = {}
    table_stats: List[Dict[str, Any]] = []
    used_ids = set()
    default_height = 3.6
    for tname, idx, raw_row, payload in candidate_rows:
        norm_row, raw_g = payload["norm"], payload["geom"]
        cat_raw = _pick(norm_row, CATEGORY_KEYS)
        name_raw = _pick(norm_row, NAME_KEYS)
        raw_val = _pick(norm_row, RAW_KEYS)
        if isinstance(raw_val, (dict, list)):
            raw_text = json.dumps(raw_val, ensure_ascii=False)
        else:
            raw_text = str(raw_val or "")
        if not name_raw and raw_text:
            name_raw = raw_text.split()[0][:40] if raw_text.split() else ""
        name = str(name_raw or "").strip()[:80]
        sheet = str(_pick(norm_row, SHEET_KEYS) or "知识库导入图").strip()[:120]
        layer = str(_pick(norm_row, LAYER_KEYS) or "").strip()[:80]
        storey = _norm_storey(_pick(norm_row, STOREY_KEYS))
        storeys_seen.append(storey)
        if sheet and sheet not in sheets:
            sheets.append(sheet)
        if layer and layer not in layers:
            layers.append(layer)
        category = _map_category(cat_raw, name, raw_text)
        if not category:
            unresolved.append({"table": tname, "row": idx, "kb_category": str(cat_raw or ""), "name": name,
                               "storey": storey, "sheet": sheet, "layer": layer,
                               "reason": "unmapped_category", "raw_sample": _compact_row(raw_row, 200)})
            continue
        slug = re.sub(r"[^0-9a-zA-Z]+", "_", tname).strip("_")[:20] or "t"
        eid_base = f"KB_{slug}_{idx:04d}"
        eid = eid_base
        n = 1
        while eid in used_ids:
            n += 1
            eid = f"{eid_base}_{n}"
        base = {"sheet": sheet, "layer": layer, "method": "knowledge_base_sqlite", "table": tname, "row": idx}
        el, reason = _build_element(raw_g, geom_scale_by_table.get(tname, 1.0), coord_scale_by_table.get(tname, 1.0),
                                    category, name, raw_text, storey, default_height, base, eid, assumptions)
        if el is None:
            unresolved.append({"table": tname, "row": idx, "kb_category": str(cat_raw or ""), "name": name,
                               "storey": storey, "sheet": sheet, "layer": layer,
                               "reason": reason or "geometry_unresolved", "raw_sample": _compact_row(raw_row, 200)})
            continue
        used_ids.add(eid)
        elements.append(el)
        categories[category] = categories.get(category, 0) + 1

    for t in tables:
        if t["name"] in candidate_tables:
            cnt = sum(1 for e in elements if e["source"]["table"] == t["name"])
            unr = sum(1 for u in unresolved if u["table"] == t["name"])
            table_stats.append({"name": t["name"], "rows": len(t["rows"]), "mapped": cnt, "unresolved": unr,
                                "coord_scale": coord_scale_by_table.get(t["name"], 1.0),
                                "geom_scale": geom_scale_by_table.get(t["name"], 1.0)})

    # 楼层表（若知识库提供 storeys 表，读取 elevation/height）
    storey_meta: Dict[str, Tuple[float, float]] = {}
    for t in tables:
        cols = {_nk(c) for c in t["columns"]}
        if "floor" in t["name"].lower() or "storey" in t["name"].lower() or "楼层" in t["name"]:
            if any(c in cols for c in ("elevation", "height", "elev", "storeyheight")):
                for nr in t["norm_rows"]:
                    sid = _norm_storey(_pick(nr, STOREY_KEYS + ["id", "name"]))
                    elev = _num(_pick(nr, ["elevation", "elev", "底标高"]))
                    h = _num(_pick(nr, ["height", "storeyheight", "层高"]))
                    if elev is not None and h is not None:
                        storey_meta[sid] = (elev, h)

    storeys, assumed = _make_storeys(storeys_seen, storey_meta)
    storey_map = {s["id"]: s for s in storeys}
    for el in elements:
        if el["storey"] not in storey_map:
            el["storey"] = "F1"
    # 层高调整：柱/墙缺省高度先按 3.6m 占位，这里替换为所在楼层的实际层高（若有楼层表则用表内层高）
    for i, note in enumerate(assumptions):
        eid = note.split(":", 1)[0]
        for el in elements:
            if el["id"] != eid:
                continue
            h_actual = float(storey_map.get(el["storey"], {}).get("height") or 3.6)
            if "柱高按所在楼层默认层高" in note:
                el["geometry"]["height"] = h_actual
                assumptions[i] = f"{eid}: 柱高按所在楼层默认层高 {h_actual:.2f}m"
            elif "墙高按所在楼层默认层高" in note:
                el["geometry"]["height"] = h_actual
                el["geometry"]["z2"] = float(el["geometry"].get("z1", 0.0)) + h_actual
                assumptions[i] = f"{eid}: 墙高按所在楼层默认层高 {h_actual:.2f}m"

    warnings: List[str] = []
    if assumed:
        warnings.append("楼层标高/层高为自动假设（F1 0.0m、层高 3.6m；BASE -1.8m/1.8m），请按施工图楼层表核对后再算量。")
    for st in table_stats:
        if st["coord_scale"] == 0.001:
            warnings.append(f"表 `{st['name']}`：坐标按毫米识别并换算为米（×0.001）。")
        if st["geom_scale"] == 0.001:
            warnings.append(f"表 `{st['name']}`：截面/尺寸按毫米识别并换算为米（×0.001）。")
    if unresolved:
        warnings.append(f"{len(unresolved)} 行未进入模型（类别未映射或缺少显式几何/尺寸），见 unresolved_samples，禁止把识别数量直接当工程量。")
    if not elements:
        warnings.append("未映射到任何可建模构件；请检查 SQLite 表/列或使用 --handoff 提供符合 model_spec 的 JSON。")
    warnings.append("本桥接只转录知识库中的显式类别与几何；冲突记录以原始来源复核为准，不替代 GTJ/GQI 客户端识别。")

    wiki = _read_wiki(wiki_files)
    source_proj = project or f"CAD 知识库导入（{sqlite_path.name}）"
    spec = {
        "meta": {
            "tool": "cad-building-modeler/kb-bridge",
            "version": VERSION,
            "project": source_proj,
            "generated_at": date.today().isoformat(),
            "knowledge_base": {
                "source_type": "sqlite",
                "source": str(sqlite_path),
                "tables": candidate_tables,
                "candidate_rows": len(candidate_rows),
                "mapped_elements": len(elements),
                "unresolved_rows": len(unresolved),
                "sheets": sheets,
                "layers": layers,
                "categories": categories,
                "wiki_files": [w["file"] for w in wiki],
                "warnings": warnings,
            },
            "extraction": {
                "sheets": len(sheets), "elements": len(elements), "parsed_labels": len(elements),
                "unmatched_count": len(unresolved), "unmatched": unresolved[:60],
                "recognition": {"source": "knowledge_base", "kb_bridge": {
                    "mapped_elements": len(elements), "unresolved_rows": len(unresolved),
                }},
            },
        },
        "settings": dict(DEFAULT_SETTINGS),
        "storeys": storeys,
        "grids": {},
        "elements": elements,
    }
    digest = {
        "generated_at": date.today().isoformat(),
        "source": {"type": "sqlite", "path": str(sqlite_path)},
        "tables": digest_tables,
        "candidate_tables": candidate_tables,
        "table_stats": table_stats,
        "summary": {"candidate_rows": len(candidate_rows), "mapped_elements": len(elements),
                    "unresolved_rows": len(unresolved), "categories": categories},
        "categories": categories,
        "storeys": storeys,
        "storey_assumption": assumed,
        "sheets": sheets,
        "layers": layers,
        "wiki_files": wiki,
        "unresolved_samples": unresolved[:120],
        "warnings": warnings,
        "assumptions": assumptions[:80],
        "unit_assumptions": {"coord_scale_by_table": coord_scale_by_table, "geom_scale_by_table": geom_scale_by_table},
    }
    _write_outputs(out_dir, spec, digest, _render_comprehension(digest, spec))
    return {"spec": spec, "digest": digest}


def ingest_handoff(handoff_path: Path, out_dir: Path, project: Optional[str] = None) -> Dict[str, Any]:
    data = json.loads(handoff_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "elements" not in data or "storeys" not in data:
        raise ValueError("--handoff JSON 必须是 model_spec 结构（至少包含 storeys 与 elements）")
    spec = copy.deepcopy(data)
    model = validate_model(spec)  # 校验类别/楼层/几何，失败会抛 ModelValidationError
    meta = model.setdefault("meta", {})
    if project:
        meta["project"] = project
    kb = {
        "source_type": "handoff_json",
        "source": str(handoff_path),
        "candidate_rows": len(data.get("elements") or []),
        "mapped_elements": len(model["elements"]),
        "unresolved_rows": 0,
        "sheets": sorted({e.get("source", {}).get("sheet") for e in model["elements"] if e.get("source", {}).get("sheet")}),
        "layers": sorted({e.get("source", {}).get("layer") for e in model["elements"] if e.get("source", {}).get("layer")}),
        "categories": {},
        "wiki_files": [],
        "warnings": ["handoff JSON 透传模式：未经过 SQLite 自动推断，类别/几何由 handoff 文件提供。"],
    }
    for e in model["elements"]:
        kb["categories"][e["category"]] = kb["categories"].get(e["category"], 0) + 1
    meta["knowledge_base"] = kb
    meta.setdefault("tool", "cad-building-modeler/kb-bridge")
    meta["tool"] = "cad-building-modeler/kb-bridge"
    meta["version"] = VERSION
    meta.setdefault("generated_at", date.today().isoformat())
    meta.setdefault("project", f"CAD 知识库 handoff（{handoff_path.name}）")
    digest = {
        "generated_at": date.today().isoformat(),
        "source": {"type": "handoff_json", "path": str(handoff_path)},
        "tables": [], "candidate_tables": [], "table_stats": [],
        "summary": {"candidate_rows": len(data.get("elements") or []), "mapped_elements": len(model["elements"]),
                    "unresolved_rows": 0, "categories": kb["categories"]},
        "categories": kb["categories"], "storeys": model["storeys"], "storey_assumption": False,
        "sheets": kb["sheets"], "layers": kb["layers"], "wiki_files": [], "unresolved_samples": [],
        "warnings": kb["warnings"], "assumptions": [], "unit_assumptions": {},
    }
    _write_outputs(out_dir, model, digest, _render_comprehension(digest, model))
    return {"spec": model, "digest": digest}


def find_inputs(kb_path: Path) -> Tuple[Optional[Path], List[Path], Optional[Path]]:
    """返回 (sqlite_path, wiki_files, handoff_json_path)。"""
    if kb_path.is_file():
        suf = kb_path.suffix.lower()
        if suf == ".json":
            return None, [], kb_path
        if suf in {".sqlite", ".sqlite3", ".db"}:
            return kb_path, [], None
        raise ValueError(f"不支持的输入文件类型：{kb_path.suffix}（需要 .sqlite/.db/.json 或目录）")
    if kb_path.is_dir():
        dbs = sorted([p for p in kb_path.rglob("*") if p.is_file() and p.suffix.lower() in {".sqlite", ".sqlite3", ".db"}],
                     key=lambda p: (p.name.lower() not in {"cad_knowledge.sqlite", "knowledge.sqlite", "cad_knowledge.db"}, len(str(p)), str(p)))
        mds = sorted([p for p in kb_path.rglob("*.md") if p.is_file()])
        handoffs = sorted([p for p in kb_path.rglob("*.json") if p.is_file() and "handoff" in p.name.lower()])
        return (dbs[0] if dbs else None), mds, (handoffs[0] if handoffs and not dbs else None)
    raise FileNotFoundError(f"输入路径不存在：{kb_path}")


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description="把 CAD 图纸知识库（SQLite/Wiki）桥接到 cad-building-modeler（v%s）" % VERSION)
    ap.add_argument("--kb", help="知识库目录 / .sqlite / .db 文件")
    ap.add_argument("--handoff", help="符合 model_spec 的 JSON handoff 文件（storeys + elements）")
    ap.add_argument("--out", "-o", default="./kb_import", help="输出目录")
    ap.add_argument("--project", help="项目名称（可选）")
    args = ap.parse_args(argv)
    if not args.kb and not args.handoff:
        ap.error("必须提供 --kb 或 --handoff")
    out = Path(args.out)
    if args.handoff:
        res = ingest_handoff(Path(args.handoff), out, args.project)
    else:
        db, mds, handoff = find_inputs(Path(args.kb))
        if db is not None:
            res = ingest_sqlite(db, mds, out, args.project)
        elif handoff is not None:
            res = ingest_handoff(handoff, out, args.project)
        else:
            raise FileNotFoundError(f"目录中未找到 SQLite 数据库或 handoff JSON：{args.kb}")
    d = res["digest"]
    s = d["summary"]
    print(f"知识库桥接完成：候选 {s['candidate_rows']} 行 → 可建模构件 {s['mapped_elements']} 个；待补全 {s['unresolved_rows']} 行")
    print(f"输出：{out / 'knowledge_spec.json'} / comprehension.md / kb_digest.json / elements.json")
    if d.get("warnings"):
        for w in d["warnings"][:5]:
            print("  - " + w)
    if s["mapped_elements"] == 0:
        print("提示：没有生成可建模构件，请查看 comprehension.md 的待补全表，或使用 --handoff 提供标准 model_spec。", file=sys.stderr)
    return 0 if s["mapped_elements"] > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())