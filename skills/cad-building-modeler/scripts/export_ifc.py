#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_ifc.py — 将参数化模型导出为 Revit 友好的 IFC4（v2.8.0）

目标链路：
  本插件模型 → building_model.ifc → Revit「文件→打开→IFC」转成可编辑原生模型
  → 广联达BIM算量 Revit 插件导出 GFC → GTJ「导入 GFC」
  → Revit to GFC for GQI 导出 GFC → GQI「导入Revit三维实体 / 导入GFC」

v2.5.0 针对 Revit / 广联达兼容性做的增强：
  - 中文 STEP 字符串按 ISO-10303-21 用 \\X2\\...\\X0\\ 转义，Revit 可正确显示中文；
  - 每个构件增加 IfcXxxType 与 IfcRelDefinesByType，类型名 = \"广联达类别 + 图面编号\"
    （如 \"框架柱 KZ1\"、\"框架梁 KL1\"、\"给水管道 JL-1\"），便于广联达构件转化识别；
  - 机电使用标准 IFC4 类：IfcPipeSegment / IfcDuctSegment / IfcCableCarrierSegment /
    IfcValve / IfcFan / IfcElectricDistributionBoard，并增加 IfcDistributionSystem 系统分组；
  - 混凝土/砌体/钢材写入 IfcMaterial + IfcRelAssociatesMaterial；
  - 门窗与宿主墙写入 IfcRelVoidsElement + IfcOpeningElement，Revit 打开后墙体真实开洞；
  - 修正梁/墙/门窗/板的竖向定位，使 Revit 中几何与楼层标高一致；
  - Body 使用 IfcGeometricRepresentationSubContext；保留 Pset_Glodon 与工程量属性集。
"""
from __future__ import annotations

import math
import uuid
from typing import Any, Dict, List, Optional, Tuple

from model_schema import KIND_CN, segment_length_2d, segment_length_3d
from quantities import compute_quantities, parse_main_bars, parse_stirrup
import civil_rules

IFC_NS = uuid.UUID("7d2f3c1e-5b7a-4c11-9e3a-2f6c8a1b4d5e")
IFC_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
EXPORT_VERSION = "2.8.0"


def ifc_guid(key: str) -> str:
    h = uuid.uuid5(IFC_NS, key).hex
    n = int(h, 16)
    out = []
    for _ in range(22):
        out.append(IFC_CHARSET[n & 63])
        n >>= 6
    return "".join(reversed(out))


def _s(v: Any) -> str:
    """IFC STEP 字符串转义（ISO-10303-21）：ASCII 原样，非 ASCII 用 \\X2\\...\\X0\\。"""
    if v is None:
        return "$"
    s = str(v)
    out: List[str] = []
    buf: List[int] = []

    def flush() -> None:
        if buf:
            out.append("\\X2\\" + "".join(f"{x:04X}" for x in buf) + "\\X0\\")
            buf.clear()

    for ch in s:
        o = ord(ch)
        if ch == "'":
            flush()
            out.append("''")
        elif ch == "\\":
            flush()
            out.append("\\\\")
        elif ch == "\r":
            flush()
            out.append("\\X\\0D")
        elif ch == "\n":
            flush()
            out.append("\\X\\0A")
        elif 32 <= o <= 126:
            flush()
            out.append(ch)
        elif o <= 0xFFFF:
            buf.append(o)
        else:
            o -= 0x10000
            buf.extend((0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)))
    flush()
    return "'" + "".join(out) + "'"


def _num(v: float) -> str:
    if abs(v) < 1e-12:
        return "0."
    s = f"{v:.6f}".rstrip("0")
    if s.endswith("."):
        s += "0"
    return s


def _ref(i: int) -> str:
    return f"#{i}"


def _pt(p: Tuple[float, float, float]) -> str:
    return f"({_num(p[0])},{_num(p[1])},{_num(p[2])})"


class _Writer:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self.n = 0

    def add(self, entity: str, args: str) -> int:
        self.n += 1
        self.lines.append(f"#{self.n}={entity}({args});")
        return self.n


def _unit_vec(dx: float, dy: float, dz: float) -> Tuple[float, float, float]:
    L = math.sqrt(dx * dx + dy * dy + dz * dz)
    if L < 1e-12:
        return (1.0, 0.0, 0.0)
    return (dx / L, dy / L, dz / L)


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _stable_refdir(axis: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """给 3D 轴一个不与轴平行的参考方向，优先保持“上方向”。"""
    if abs(axis[2]) < 0.9:
        return (0.0, 0.0, 1.0)
    # 立管/竖井：绕开 Z，取水平参考方向
    ref = (1.0, 0.0, 0.0)
    d = _dot(ref, axis)
    return _unit_vec(ref[0] - axis[0] * d, ref[1] - axis[1] * d, ref[2] - axis[2] * d)


def _add_placement(w: _Writer, origin: Tuple[float, float, float],
                   axis: Tuple[float, float, float] = (0.0, 0.0, 1.0),
                   refdir: Tuple[float, float, float] = (1.0, 0.0, 0.0),
                   parent: Optional[int] = None) -> Tuple[int, int]:
    """返回 (IfcLocalPlacement id, IfcAxis2Placement3D id)。"""
    loc = w.add("IFCCARTESIANPOINT", _pt(origin))
    ax = w.add("IFCDIRECTION", f"({_num(axis[0])},{_num(axis[1])},{_num(axis[2])})")
    rd = w.add("IFCDIRECTION", f"({_num(refdir[0])},{_num(refdir[1])},{_num(refdir[2])})")
    ax3 = w.add("IFCAXIS2PLACEMENT3D", f"{_ref(loc)},{_ref(ax)},{_ref(rd)}")
    place = w.add("IFCLOCALPLACEMENT", f"{_ref(parent) if parent else '$'},{_ref(ax3)}")
    return place, ax3


def _add_rect_solid(w: _Writer, ctx: int, origin: Tuple[float, float, float],
                    axis: Tuple[float, float, float], refdir: Tuple[float, float, float],
                    xdim: float, ydim: float, depth: float,
                    parent: Optional[int] = None) -> Tuple[int, int]:
    """沿 local Z 拉伸矩形，返回 (placement_id, product_definition_shape_id)。"""
    place, _ = _add_placement(w, origin, axis, refdir, parent)
    loc2 = w.add("IFCCARTESIANPOINT", "(0.,0.)")
    pos2 = w.add("IFCAXIS2PLACEMENT2D", f"{_ref(loc2)},$")
    prof = w.add("IFCRECTANGLEPROFILEDEF", f".AREA.,$,{_ref(pos2)},{_num(xdim)},{_num(ydim)}")
    dir_z = w.add("IFCDIRECTION", "(0.,0.,1.)")
    solid = w.add("IFCEXTRUDEDAREASOLID", f"{_ref(prof)},$,{_ref(dir_z)},{_num(depth)}")
    rep = w.add("IFCSHAPEREPRESENTATION", f"{_ref(ctx)},'Body','SweptSolid',({_ref(solid)})")
    pds = w.add("IFCPRODUCTDEFINITIONSHAPE", f"$,$,({_ref(rep)})")
    return place, pds


def _add_circle_solid(w: _Writer, ctx: int, origin, axis, refdir, radius: float, depth: float,
                      parent: Optional[int] = None) -> Tuple[int, int]:
    place, _ = _add_placement(w, origin, axis, refdir, parent)
    loc2 = w.add("IFCCARTESIANPOINT", "(0.,0.)")
    pos2 = w.add("IFCAXIS2PLACEMENT2D", f"{_ref(loc2)},$")
    prof = w.add("IFCCIRCLEPROFILEDEF", f".AREA.,$,{_ref(pos2)},{_num(radius)}")
    dir_z = w.add("IFCDIRECTION", "(0.,0.,1.)")
    solid = w.add("IFCEXTRUDEDAREASOLID", f"{_ref(prof)},$,{_ref(dir_z)},{_num(depth)}")
    rep = w.add("IFCSHAPEREPRESENTATION", f"{_ref(ctx)},'Body','SweptSolid',({_ref(solid)})")
    pds = w.add("IFCPRODUCTDEFINITIONSHAPE", f"$,$,({_ref(rep)})")
    return place, pds


def _add_swept_disk(w: _Writer, ctx: int, points: List[Tuple[float, float, float]], radius: float,
                    parent_place: Optional[int] = None) -> Tuple[int, int]:
    """用 IfcSweptDiskSolid 表示钢筋/管道/配管；points 为世界坐标。"""
    place, _ = _add_placement(w, (0.0, 0.0, 0.0), parent=parent_place)
    pids = [w.add("IFCCARTESIANPOINT", _pt(p)) for p in points]
    poly = w.add("IFCPOLYLINE", "(" + ",".join(_ref(p) for p in pids) + ")")
    swept = w.add("IFCSWEPTDISKSOLID", f"{_ref(poly)},{_num(radius)},$,$,$")
    rep = w.add("IFCSHAPEREPRESENTATION", f"{_ref(ctx)},'Body','SweptSolid',({_ref(swept)})")
    pds = w.add("IFCPRODUCTDEFINITIONSHAPE", f"$,$,({_ref(rep)})")
    return place, pds


def _rect_geometry(e: Dict[str, Any]) -> Dict[str, Any]:
    """为 IFC 计算 (origin, axis, refdir, xdim, ydim, depth, shape)。

    模型标高约定（v2.5.0 起与 cad_extract 对齐）：
      - 柱/基础/设备: z 为底面，向上拉伸 height；
      - 梁: z1 为梁顶，向下占 height；
      - 板: z 为板顶，向下占 thickness；
      - 墙: bottom_z 为墙底，向上占 height；
      - 门窗: z 为洞口底，向上占 height；
      - 风管/桥架: z1/z2 为中心线，截面围绕中心线。
    """
    g = e["geometry"]
    k = e["kind"]
    up = (0.0, 0.0, 1.0)
    if k in {"column", "footing", "pile_cap", "equipment", "valve"}:
        return dict(origin=(g["x"], g["y"], g.get("z", 0.0)), axis=up, refdir=(1.0, 0.0, 0.0),
                    xdim=g["width"], ydim=g["depth"], depth=g["height"], shape="rect")
    if k == "pile":
        dia = g.get("diameter", g.get("width", 0.5))
        return dict(origin=(g["x"], g["y"], g.get("z", 0.0)), axis=up, refdir=(1.0, 0.0, 0.0),
                    radius=dia / 2.0, depth=g["height"], shape="circle")
    if k == "beam":
        L = segment_length_2d(g)
        dx, dy = g["x2"] - g["x1"], g["y2"] - g["y1"]
        ax = _unit_vec(dx, dy, 0.0)
        h = g["height"]
        # z1 为梁顶：截面中心放在 z1 - h/2，使梁占 [z1-h, z1]
        return dict(origin=(g["x1"], g["y1"], g.get("z1", 0.0) - h / 2.0), axis=ax, refdir=up,
                    xdim=h, ydim=g["width"], depth=L, shape="rect")
    if k == "wall":
        L = segment_length_2d(g)
        dx, dy = g["x2"] - g["x1"], g["y2"] - g["y1"]
        ax = _unit_vec(dx, dy, 0.0)
        h = g.get("height", 3.6)
        # 截面中心放在 bottom_z + h/2，使墙占 [bottom_z, bottom_z+h]
        return dict(origin=(g["x1"], g["y1"], g.get("bottom_z", 0.0) + h / 2.0), axis=ax, refdir=up,
                    xdim=h, ydim=g.get("thickness", 0.2), depth=L, shape="rect")
    if k == "slab":
        t = g["thickness"]
        # z 为板顶：从 z-t 拉伸到 z
        return dict(origin=(g["x"] + g["width"] / 2.0, g["y"] + g["depth"] / 2.0, g.get("z", 0.0) - t),
                    axis=up, refdir=(1.0, 0.0, 0.0), xdim=g["width"], ydim=g["depth"],
                    depth=t, shape="rect")
    if k == "stair":
        return dict(origin=(g["x"] + g["width"] / 2.0, g["y"] + g["depth"] / 2.0, g.get("z", 0.0)),
                    axis=up, refdir=(1.0, 0.0, 0.0), xdim=g["width"], ydim=g["depth"],
                    depth=g["thickness"], shape="rect")
    if k in {"door", "window"}:
        ang = math.radians(g.get("angle_deg", 0.0))
        ax = _unit_vec(math.cos(ang), math.sin(ang), 0.0)
        w = g["width"]
        h = g["height"]
        origin = (g["x"] - w / 2.0 * ax[0], g["y"] - w / 2.0 * ax[1], g.get("z", 0.0) + h / 2.0)
        return dict(origin=origin, axis=ax, refdir=up,
                    xdim=h, ydim=g.get("thickness", 0.04), depth=w, shape="rect")
    if k in {"duct", "cable_tray"}:
        L = segment_length_3d(g)
        dx, dy, dz = g["x2"] - g["x1"], g["y2"] - g["y1"], g.get("z2", g.get("z1", 0.0)) - g.get("z1", 0.0)
        ax = _unit_vec(dx, dy, dz)
        if k == "duct":
            w, h = g.get("width_mm", 800.0) / 1000.0, g.get("height_mm", 400.0) / 1000.0
        else:
            w, h = g.get("width_mm", 300.0) / 1000.0, g.get("height_mm", 100.0) / 1000.0
        return dict(origin=(g["x1"], g["y1"], g.get("z1", 0.0)), axis=ax, refdir=_stable_refdir(ax),
                    xdim=h, ydim=w, depth=L, shape="rect")
    return {}


def _equipment_text(e: Dict[str, Any]) -> str:
    return " ".join([str(e.get("category", "")), str(e.get("name", ""))] + [str(x) for x in (e.get("tags") or [])])


def _equipment_entity(e: Dict[str, Any]) -> str:
    txt = _equipment_text(e)
    cat = e.get("category", "")
    if cat in {"配电箱", "弱电设备", "消防电设备", "弱电箱", "消防电箱"} or any(k in txt for k in ("配电箱", "弱电箱", "控制主机", "控制器")):
        return "IFCELECTRICDISTRIBUTIONBOARD"
    if "风机" in txt:
        return "IFCFAN"
    return "IFCBUILDINGELEMENTPROXY"


_ENTITY_TYPE = {
    "footing": "IFCFOOTING", "pile_cap": "IFCFOOTING", "pile": "IFCPILE",
    "column": "IFCCOLUMN", "beam": "IFCBEAM", "slab": "IFCSLAB", "wall": "IFCWALL",
    "stair": "IFCSTAIR", "door": "IFCDOOR", "window": "IFCWINDOW",
    "pipe": "IFCPIPESEGMENT", "duct": "IFCDUCTSEGMENT",
    "cable_tray": "IFCCABLECARRIERSEGMENT", "conduit": "IFCCABLECARRIERSEGMENT",
    "valve": "IFCVALVE",
}

_TYPE_ENTITY = {
    "IFCFOOTING": "IFCFOOTINGTYPE", "IFCPILE": "IFCPILETYPE", "IFCCOLUMN": "IFCCOLUMNTYPE",
    "IFCBEAM": "IFCBEAMTYPE", "IFCSLAB": "IFCSLABTYPE", "IFCWALL": "IFCWALLTYPE",
    "IFCSTAIR": "IFCSTAIRTYPE", "IFCDOOR": "IFCDOORTYPE", "IFCWINDOW": "IFCWINDOWTYPE",
    "IFCPIPESEGMENT": "IFCPIPESEGMENTTYPE", "IFCDUCTSEGMENT": "IFCDUCTSEGMENTTYPE",
    "IFCCABLECARRIERSEGMENT": "IFCCABLECARRIERSEGMENTTYPE",
    "IFCVALVE": "IFCVALVETYPE", "IFCFAN": "IFCFANTYPE",
    "IFCELECTRICDISTRIBUTIONBOARD": "IFCELECTRICDISTRIBUTIONBOARDTYPE",
    "IFCBUILDINGELEMENTPROXY": "IFCBUILDINGELEMENTPROXYTYPE",
}


def _predefined(e: Dict[str, Any]) -> str:
    k, g = e["kind"], e["geometry"]
    if k == "footing":
        return {"条形基础": ".STRIP_FOOTING.", "筏板基础": ".PAD_FOOTING."}.get(e["category"], ".PAD_FOOTING.")
    if k == "pile_cap":
        return ".PILE_CAP."
    if k == "pile":
        return ".BORED."
    if k == "column":
        return ".COLUMN."
    if k == "beam":
        return ".BEAM."
    if k == "slab":
        return ".FLOOR."
    if k == "wall":
        return ".SHEAR." if e["category"] == "剪力墙" else ".STANDARD."
    if k == "stair":
        return ".STRAIGHT_RUN_STAIR."
    if k == "door":
        return ".DOOR."
    if k == "window":
        return ".WINDOW."
    if k == "pipe":
        return ".RIGIDSEGMENT."
    if k == "duct":
        return ".RIGIDSEGMENT."
    if k == "cable_tray":
        return ".CABLETRAYSEGMENT."
    if k == "conduit":
        return ".CONDUITSEGMENT."
    if k == "valve":
        nm = str(e.get("name", ""))
        if "止回" in nm or "HC" in nm.upper():
            return ".CHECK."
        if "闸阀" in nm or "ZJ" in nm.upper() or "蝶阀" in nm:
            return ".ISOLATING."
        return ".NOTDEFINED."
    if k == "equipment":
        etxt = _equipment_text(e)
        if _equipment_entity(e) == "IFCELECTRICDISTRIBUTIONBOARD":
            return ".DISTRIBUTIONBOARD."
        if _equipment_entity(e) == "IFCFAN":
            return ".TUBEAXIAL."
        return ".NOTDEFINED."
    return ".NOTDEFINED."


def _entity_type(e: Dict[str, Any]) -> str:
    if e["kind"] == "equipment":
        return _equipment_entity(e)
    return _ENTITY_TYPE.get(e["kind"], "IFCBUILDINGELEMENTPROXY")


def _revit_type_name(e: Dict[str, Any]) -> str:
    """Revit 类型名：广联达类别 + 图面编号，例如 \"框架柱 KZ1\"、\"给水管道 JL-1\"。"""
    cat = e.get("category", "")
    name = e.get("name") or e.get("id", "")
    name = str(name).strip()
    if not name:
        return cat
    if name.startswith(cat):
        return name
    return f"{cat} {name}"


def _material_name(e: Dict[str, Any]) -> str:
    m = str(e.get("material", "") or "").lower()
    grade = str(e.get("concrete_grade", "") or "").strip()
    # v2.7：安装管道/配管/阀门优先使用规则引擎解析出的中文管材名（给水用PP-R、排水用PVC-U、镀锌钢管…）
    if e.get("discipline") == "mep" and e.get("material_cn"):
        return str(e["material_cn"])
    if "masonry" in m:
        return "砌体"
    if "reinforced" in m or "concrete" in m:
        dur = str(e.get("concrete_durability", "") or "").strip()
        if grade:
            return f"{grade}{(' ' + dur) if dur else ''} 混凝土"
        return "混凝土"
    if "galvanized" in m:
        return "镀锌钢板"
    if "steel" in m:
        return "钢"
    if "plastic" in m or "upvc" in m or "pvc" in m:
        return "塑料（UPVC）"
    return m or "未指定材料"


def _system_predefined(system: str) -> str:
    s = str(system or "")
    if s == "热水" or "热水" in s:
        return ".DOMESTICHOTWATER."
    if "给水" in s:
        return ".DOMESTICCOLDWATER."
    if "中水" in s:
        return ".DOMESTICCOLDWATER."
    if "排水" in s:
        return ".DRAINAGE."
    if "消防" in s or "火灾" in s:
        return ".FIREPROTECTION."
    if "空调水" in s:
        return ".CHILLEDWATER."
    if "防排烟" in s:
        return ".EXHAUST."
    if "空调风" in s or "通风" in s:
        return ".VENTILATION."
    if "弱电" in s:
        return ".COMMUNICATION."
    if "强电" in s:
        return ".ELECTRICAL."
    return ".NOTDEFINED."


def _add_pset(w: _Writer, owner: int, element_id: int, props: List[Tuple[str, str]]) -> int:
    prop_ids = []
    for name, val in props:
        if val is None or val == "":
            continue
        nom = w.add("IFCPROPERTYSINGLEVALUE", f"{_s(name)},$,IFCLABEL({_s(val)}),$")
        prop_ids.append(_ref(nom))
    if not prop_ids:
        return 0
    ps = w.add("IFCPROPERTYSET", f"{_s(ifc_guid(f'pset-{element_id}-{len(w.lines)}'))},{_ref(owner)},{_s('Pset_Glodon')},$,({','.join(prop_ids)})")
    rel = w.add("IFCRELDEFINESBYPROPERTIES",
                f"{_s(ifc_guid(f'relpset-{element_id}-{ps}'))},{_ref(owner)},$,$,({_ref(element_id)}),{_ref(ps)}")
    return rel


def _add_quantities(w: _Writer, owner: int, element_id: int, q: Dict[str, Any]) -> int:
    qrefs = []
    pairs = [
        ("NetVolume", "IFCQUANTITYVOLUME", q.get("concrete_m3", 0.0) + q.get("masonry_m3", 0.0), "m3"),
        ("FormworkArea", "IFCQUANTITYAREA", q.get("formwork_m2", 0.0), "m2"),
        ("RebarWeight", "IFCQUANTITYWEIGHT", q.get("rebar_kg", 0.0), "kg"),
        ("Length", "IFCQUANTITYLENGTH", q.get("length_m", 0.0), "m"),
        ("SurfaceArea", "IFCQUANTITYAREA", q.get("surface_m2", 0.0), "m2"),
        ("Weight", "IFCQUANTITYWEIGHT", q.get("weight_kg", 0.0), "kg"),
        ("Count", "IFCQUANTITYCOUNT", q.get("count", 0.0), "count"),
    ]
    for name, ent, val, unit in pairs:
        if val and val > 1e-9:
            qid = w.add(ent, f"{_s(name)},$,$,{_num(float(val))},$")
            qrefs.append(_ref(qid))
    if not qrefs:
        return 0
    eq = w.add("IFCELEMENTQUANTITY", f"{_s(ifc_guid(f'qto-{element_id}'))},{_ref(owner)},'BaseQuantities',$,$,({','.join(qrefs)})")
    rel = w.add("IFCRELDEFINESBYPROPERTIES", f"{_s(ifc_guid(f'relqto-{element_id}'))},{_ref(owner)},$,$,({_ref(element_id)}),{_ref(eq)}")
    return rel


def _add_bar_entity(w: _Writer, owner: int, ctx: int, tag: str, desc: str,
                    pts: List[Tuple[float, float, float]], d_m: float, steel_grade: str,
                    predefined: str, bar_len: Optional[float] = None) -> int:
    """生成单个 IfcReinforcingBar 实体（SweptDiskSolid 可视化）；返回实体 id。"""
    place, pds = _add_swept_disk(w, ctx, pts, d_m / 2.0)
    area = math.pi * (d_m / 2.0) ** 2
    if bar_len is None:
        bar_len = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    steel = civil_rules.normalize_steel_grade(steel_grade or "HRB400")
    ent = w.add("IFCREINFORCINGBAR",
                f"{_s(ifc_guid('rebar-' + tag))},{_ref(owner)},{_s(tag)},{_s(desc)},{_s('Rebar')},"
                f"{_ref(place)},{_ref(pds)},{_s(tag)},{_s(steel)},{_num(d_m)},{_num(area)},{_num(max(bar_len, 0.01))},"
                f"{predefined},$")
    return ent


def _closed_rect(cx: float, cy: float, z: float, hw: float, hh: float) -> List[Tuple[float, float, float]]:
    x0, x1 = cx - hw, cx + hw
    y0, y1 = cy - hh, cy + hh
    return [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z), (x0, y0, z)]


def _spread_positions(lo: float, hi: float, n: int) -> List[float]:
    if n <= 0:
        return []
    if n == 1:
        return [(lo + hi) / 2.0]
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def _column_bar_layout(e: Dict[str, Any], cover_m: float) -> List[Dict[str, Any]]:
    """按柱平法明细（角筋/B边每侧/H边每侧 或 全部纵筋）生成纵向钢筋布置。"""
    g = e["geometry"]
    rb = e.get("rebar") or {}
    b, h, H = g["width"], g["depth"], g["height"]
    cx, cy, z = g["x"], g["y"], g.get("z", 0.0)
    st = parse_stirrup(rb.get("stirrup"))
    stirrup_d = (st["diameter_mm"] / 1000.0) if st else 0.0
    max_d = 0.025
    for grp in parse_main_bars(rb.get("main")):
        max_d = max(max_d, grp["diameter_mm"] / 1000.0)
    edge_x = max(b / 2.0 - cover_m - stirrup_d - max_d / 2.0, 0.02)
    edge_y = max(h / 2.0 - cover_m - stirrup_d - max_d / 2.0, 0.02)
    z0, z1 = z + cover_m, z + H - cover_m
    bars: List[Dict[str, Any]] = []

    def add_bar(px: float, py: float, grp: Dict[str, Any], tag_suffix: str, desc: str = "柱纵筋（示意）") -> None:
        d = grp["diameter_mm"] / 1000.0
        bars.append({"pts": [(px, py, z0), (px, py, z1)], "d": d, "grade": grp["grade"],
                     "tag": f"{e['id']}-{tag_suffix}", "desc": desc, "predef": ".MAIN.",
                     "bar_len": max(z1 - z0, 0.02)})

    detail = rb.get("main_detail") or {}
    use_layout = bool(detail.get("corner") or detail.get("b_side") or detail.get("h_side"))
    if use_layout:
        # 1) 角筋：每个角布1根；若角筋组总数>4，多余钢筋在角部沿短边略作偏移
        corner_groups = civil_rules.parse_bar_groups(rb.get("corner"))
        corner_flat: List[Dict[str, Any]] = []
        for grp in corner_groups:
            corner_flat.extend([dict(grp) for _ in range(int(grp["count"]))])
        corners = [(-edge_x, -edge_y), (edge_x, -edge_y), (edge_x, edge_y), (-edge_x, edge_y)]
        for i, grp in enumerate(corner_flat):
            px, py = corners[i % 4]
            extra = i // 4
            if extra:
                px = px - math.copysign(min(0.04 * extra, edge_x * 0.5), px)
                py = py - math.copysign(min(0.04 * extra, edge_y * 0.5), py)
            add_bar(cx + px, cy + py, grp, f"CORNER-{i+1}", "柱角筋（示意）")
        # 2) B边每侧中部筋：在上下两条 b 边内等距布置，两侧各一份
        b_groups = civil_rules.parse_bar_groups(rb.get("b_side"))
        b_flat: List[Dict[str, Any]] = []
        for grp in b_groups:
            b_flat.extend([dict(grp) for _ in range(int(grp["count"]))])
        n_b = len(b_flat)
        for j, grp in enumerate(b_flat):
            px = -edge_x + 2 * edge_x * (j + 1) / (n_b + 1) if n_b else 0.0
            add_bar(cx + px, cy - edge_y, grp, f"BSIDE-S-{j+1}", "柱B边中部筋（下侧，示意）")
            add_bar(cx + px, cy + edge_y, grp, f"BSIDE-N-{j+1}", "柱B边中部筋（上侧，示意）")
        # 3) H边每侧中部筋：在左右两条 h 边内等距布置，两侧各一份
        h_groups = civil_rules.parse_bar_groups(rb.get("h_side"))
        h_flat: List[Dict[str, Any]] = []
        for grp in h_groups:
            h_flat.extend([dict(grp) for _ in range(int(grp["count"]))])
        n_h = len(h_flat)
        for j, grp in enumerate(h_flat):
            py = -edge_y + 2 * edge_y * (j + 1) / (n_h + 1) if n_h else 0.0
            add_bar(cx - edge_x, cy + py, grp, f"HSIDE-W-{j+1}", "柱H边中部筋（左侧，示意）")
            add_bar(cx + edge_x, cy + py, grp, f"HSIDE-E-{j+1}", "柱H边中部筋（右侧，示意）")
    else:
        # 全部纵筋/未拆分：按矩形周长布置
        groups = parse_main_bars(rb.get("main"))
        flat: List[Dict[str, Any]] = []
        for grp in groups:
            flat.extend([dict(grp) for _ in range(int(grp["count"]))])
        total = len(flat)
        if total == 0:
            return []
        # 按周长均匀布点（起点在左下角），不设12根上限以保持与标注根数一致（极大数量时最多120根示意）
        total_vis = min(total, 120)
        per = 2 * (2 * edge_x + 2 * edge_y)
        for i in range(total_vis):
            sdist = per * i / total_vis if total_vis > 1 else 0.0
            if sdist <= 2 * edge_x:
                px, py = -edge_x + sdist, -edge_y
            elif sdist <= 2 * edge_x + 2 * edge_y:
                px, py = edge_x, -edge_y + (sdist - 2 * edge_x)
            elif sdist <= 4 * edge_x + 2 * edge_y:
                px, py = edge_x - (sdist - 2 * edge_x - 2 * edge_y), edge_y
            else:
                px, py = -edge_x, edge_y - (sdist - 4 * edge_x - 2 * edge_y)
            grp = flat[i % len(flat)]
            add_bar(cx + px, cy + py, grp, f"MAIN-{i+1}", "柱纵筋（示意）")

    # 4) 箍筋：按代表性标高生成闭合环（端部/加密区边界/中部），完整根数见工程量
    if st:
        sd = st["diameter_mm"] / 1000.0
        hw = max(b / 2.0 - cover_m - sd / 2.0, 0.02)
        hh = max(h / 2.0 - cover_m - sd / 2.0, 0.02)
        dense_each = max(0.5, H / 6.0, max(b, h))
        zs = sorted(set(round(min(max(zz, cover_m), H - cover_m), 4) for zz in (
            cover_m + 0.05, min(dense_each, H / 2.0), H / 2.0,
            max(H - dense_each, H / 2.0), H - cover_m - 0.05)))
        for i, zz in enumerate(zs):
            pts = _closed_rect(cx, cy, z + zz, hw, hh)
            per = 2 * (2 * hw + 2 * hh) + 2 * 11.9 * sd
            bars.append({"pts": pts, "d": sd, "grade": st["grade"],
                         "tag": f"{e['id']}-STIRRUP-{i+1}",
                         "desc": f"柱箍筋（{st.get('stirrup_type', '')}，{st['grade']} d={st['diameter_mm']:g}@{st['spacing_dense_mm']:g}/{st['spacing_normal_mm']:g}，代表{len(zs)}道）",
                         "predef": ".RING.", "bar_len": per})

    # 5) 节点区箍筋：按柱顶节点核心区 2 道示意
    jst = parse_stirrup(rb.get("joint_stirrup"))
    if jst:
        sd = jst["diameter_mm"] / 1000.0
        hw = max(b / 2.0 - cover_m - sd / 2.0, 0.02)
        hh = max(h / 2.0 - cover_m - sd / 2.0, 0.02)
        for i, zz in enumerate((H - cover_m - 0.06, H - cover_m - 0.16)):
            pts = _closed_rect(cx, cy, z + max(zz, cover_m), hw, hh)
            bars.append({"pts": pts, "d": sd, "grade": jst["grade"],
                         "tag": f"{e['id']}-JOINT-STIRRUP-{i+1}",
                         "desc": f"柱节点区箍筋（{jst['grade']} d={jst['diameter_mm']:g}@{jst['spacing_dense_mm']:g}）",
                         "predef": ".RING.",
                         "bar_len": 2 * (2 * hw + 2 * hh) + 2 * 11.9 * sd})

    # 6) 柱拉筋：沿柱高取 3 个代表标高，跨短边布置
    tie = civil_rules.parse_tie_spec(rb.get("tie"))
    if tie:
        td = tie["diameter_mm"] / 1000.0
        short_half = min(edge_x, edge_y)
        for i, zz in enumerate((cover_m + 0.1, H / 2.0, H - cover_m - 0.1)):
            pts = [(cx - short_half, cy, z + zz), (cx + short_half, cy, z + zz)]
            bars.append({"pts": pts, "d": td, "grade": tie["grade"],
                         "tag": f"{e['id']}-TIE-{i+1}",
                         "desc": f"柱拉筋（{tie['grade']} d={tie['diameter_mm']:g}@{tie['spacing_x_mm']:g}，代表3道）",
                         "predef": ".LIGATURE.",
                         "bar_len": 2 * short_half + 2 * 11.9 * td})
    return bars


def _wall_bar_layout(e: Dict[str, Any], cover_m: float) -> List[Dict[str, Any]]:
    """生成剪力墙内部钢筋示意实体：双面竖向/水平分布筋 + 拉筋（按间距抽样代表道数）。"""
    g = e["geometry"]
    rb = e.get("rebar") or {}
    x1, y1, x2, y2 = g["x1"], g["y1"], g["x2"], g["y2"]
    L = max(math.hypot(x2 - x1, y2 - y1), 0.01)
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    nx, ny = -uy, ux
    t = float(g.get("thickness", 0.2))
    H = float(g.get("height", 3.6))
    bz = float(g.get("bottom_z", 0.0))
    bars: List[Dict[str, Any]] = []

    def face_pt(s: float, off: float, z: float) -> Tuple[float, float, float]:
        return (x1 + ux * s + nx * off, y1 + uy * s + ny * off, z)

    for key, kind in (("vertical", "V"), ("horizontal", "H")):
        st = parse_stirrup(rb.get(key))
        if not st:
            continue
        d = st["diameter_mm"] / 1000.0
        sp = max(st["spacing_normal_mm"] / 1000.0, 1e-6)
        off = max(t / 2.0 - cover_m - d / 2.0, 0.01)
        if key == "vertical":
            n_full = math.floor(L / sp) + 1
            n_vis = min(n_full, 12)
            s_positions = _spread_positions(0.0, L, n_vis) if n_vis > 1 else [L / 2.0]
            z0, z1 = bz + cover_m, bz + H - cover_m
            for face, sgn in (("A", 1.0), ("B", -1.0)):
                for i, s in enumerate(s_positions):
                    pts = [face_pt(s, sgn * off, z0), face_pt(s, sgn * off, z1)]
                    bars.append({"pts": pts, "d": d, "grade": st["grade"],
                                 "tag": f"{e['id']}-WALLV-{face}-{i+1}",
                                 "desc": f"剪力墙竖向分布筋（{st['grade']} d={st['diameter_mm']:g}@{st['spacing_normal_mm']:g} 双面，共{n_full}根/面，代表{n_vis}根/面）",
                                 "predef": ".SHEAR.", "bar_len": max(z1 - z0, 0.02)})
        else:
            n_full = math.floor(H / sp) + 1
            n_vis = min(n_full, 10)
            z_positions = [bz + cover_m + (H - 2 * cover_m) * i / max(n_vis - 1, 1) for i in range(n_vis)] if n_vis > 1 else [bz + H / 2.0]
            for face, sgn in (("A", 1.0), ("B", -1.0)):
                for i, z in enumerate(z_positions):
                    pts = [face_pt(0.0, sgn * off, z), face_pt(L, sgn * off, z)]
                    bars.append({"pts": pts, "d": d, "grade": st["grade"],
                                 "tag": f"{e['id']}-WALLH-{face}-{i+1}",
                                 "desc": f"剪力墙水平分布筋（{st['grade']} d={st['diameter_mm']:g}@{st['spacing_normal_mm']:g} 双面，共{n_full}道/面，代表{n_vis}道/面）",
                                 "predef": ".SHEAR.", "bar_len": max(L, 0.02)})
    tie = civil_rules.parse_tie_spec(rb.get("tie"))
    if tie:
        d = tie["diameter_mm"] / 1000.0
        sx = max(tie["spacing_x_mm"] / 1000.0, 1e-6)
        sy = max(tie["spacing_y_mm"] / 1000.0, 1e-6)
        nx_n = min(math.floor(L / sx) + 1, 6)
        nz_n = min(math.floor(H / sy) + 1, 5)
        s_positions = _spread_positions(0.05, max(L - 0.05, 0.1), nx_n) if nx_n > 1 else [L / 2.0]
        z_positions = _spread_positions(bz + 0.05, bz + max(H - 0.05, 0.1), nz_n) if nz_n > 1 else [bz + H / 2.0]
        idx = 0
        for i, s in enumerate(s_positions):
            for j, z in enumerate(z_positions):
                # 梅花布置：奇偶行错开半格（示意）
                if "梅花" in (tie.get("layout") or "") and j % 2 == 1:
                    s_adj = min(max(s + sx / 2.0, 0.02), max(L - 0.02, 0.03))
                else:
                    s_adj = s
                off = max(t / 2.0 - cover_m, 0.01)
                p_a = face_pt(s_adj, off, z)
                p_b = face_pt(s_adj, -off, z)
                idx += 1
                bars.append({"pts": [p_a, p_b], "d": d, "grade": tie["grade"],
                             "tag": f"{e['id']}-WALLTIE-{idx}",
                             "desc": f"剪力墙拉筋（{tie['grade']} d={tie['diameter_mm']:g}@{tie['spacing_x_mm']:g}×{tie['spacing_y_mm']:g}，{tie['layout']}，代表网格{nx_n}×{nz_n}）",
                             "predef": ".LIGATURE.", "bar_len": max(2 * off, 0.02) + 2 * 11.9 * d})
    return bars


def _rebar_entities(w: _Writer, owner: int, ctx: int, e: Dict[str, Any]) -> List[Tuple[int, str]]:
    """为柱、梁、剪力墙生成内部钢筋 IfcReinforcingBar 实体（代表性布置，不代替钢筋翻样）。
    返回 [(entity_id, steel_grade)]，调用方按牌号挂接 IfcMaterial 到楼层容器。
    """
    k = e["kind"]
    g = e["geometry"]
    rb = e.get("rebar") or {}
    cover_m = float(e.get("concrete_cover_mm", 25) or 25) / 1000.0
    bar_specs: List[Dict[str, Any]] = []
    if k == "column":
        bar_specs = _column_bar_layout(e, cover_m)
    elif k == "wall" and e.get("category") == "剪力墙":
        bar_specs = _wall_bar_layout(e, cover_m)
    elif k == "beam":
        L = segment_length_2d(g)
        dx, dy = g["x2"] - g["x1"], g["y2"] - g["y1"]
        ux, uy = (dx / L, dy / L) if L > 1e-9 else (1.0, 0.0)
        nx, ny = -uy, ux
        b, h = g["width"], g["height"]
        cover = max(cover_m, 0.02)
        top_z = g.get("z1", 0.0)
        for key, zoff, desc in (("top", cover, "梁上部纵筋（示意）"), ("bottom", h - cover, "梁下部纵筋（示意）")):
            groups = parse_main_bars(rb.get(key))
            flat: List[Dict[str, Any]] = []
            for grp in groups:
                flat.extend([dict(grp) for _ in range(min(int(grp["count"]), 6))])
            n = len(flat)
            if not n:
                continue
            for i, grp in enumerate(flat):
                d = grp["diameter_mm"] / 1000.0
                off = (i - (n - 1) / 2.0) * max(b - 2 * cover, 0.05) / max(n, 1) if n > 1 else 0.0
                p1 = (g["x1"] + nx * off + ux * cover, g["y1"] + ny * off + uy * cover, top_z - zoff)
                p2 = (g["x2"] + nx * off - ux * cover, g["y2"] + ny * off - uy * cover, top_z - zoff)
                bar_specs.append({"pts": [p1, p2], "d": d, "grade": grp["grade"],
                                  "tag": f"{e['id']}-{key.upper()}-{i+1}", "desc": desc,
                                  "predef": ".MAIN.", "bar_len": max(math.dist(p1, p2), 0.01)})
    out: List[Tuple[int, str]] = []
    for bs in bar_specs:
        ent = _add_bar_entity(w, owner, ctx, bs["tag"], bs["desc"], bs["pts"], bs["d"], bs["grade"],
                              bs["predef"], bs.get("bar_len"))
        out.append((ent, civil_rules.normalize_steel_grade(bs["grade"])))
    return out


def _add_type(w: _Writer, owner: int, ent_type: str, type_name: str, pre: str, tag: str) -> int:
    """创建 IfcXxxType；返回 id。"""
    type_ent = _TYPE_ENTITY.get(ent_type, "IFCBUILDINGELEMENTPROXYTYPE")
    gid = _s(ifc_guid(f"type-{ent_type}-{type_name}"))
    desc = _s(f"Glodon/Revit 类型名：{type_name}")
    if type_ent in {"IFCDOORTYPE", "IFCWINDOWTYPE"}:
        return w.add(type_ent,
                     f"{gid},{_ref(owner)},{_s(type_name)},{desc},$,$,$,{_s(tag)},$,{pre},$,$,$")
    return w.add(type_ent,
                 f"{gid},{_ref(owner)},{_s(type_name)},{desc},$,$,$,{_s(tag)},$,{pre}")


def _add_wall_opening(w: _Writer, owner: int, ctx: int, door: Dict[str, Any], wall: Dict[str, Any],
                      wall_ref: int) -> int:
    """在宿主墙上开洞：IfcOpeningElement + IfcRelVoidsElement。返回 opening id（失败返回 0）。"""
    gd, gw = door["geometry"], wall["geometry"]
    ang = math.radians(gd.get("angle_deg", 0.0))
    n = (-math.sin(ang), math.cos(ang), 0.0)
    thickness = float(gw.get("thickness", 0.2))
    depth = thickness + 0.4  # 两边各留 0.2m，保证切穿
    wdt = float(gd["width"])
    hgt = float(gd["height"])
    z0 = float(gd.get("z", 0.0))
    # 以洞口中心为原点，沿墙法线 n 拉伸；局部 X=上，局部 Y=沿墙
    origin = (gd["x"] - n[0] * depth / 2.0, gd["y"] - n[1] * depth / 2.0, z0 + hgt / 2.0)
    place, pds = _add_rect_solid(w, ctx, origin, n, (0.0, 0.0, 1.0), hgt, wdt, depth)
    op_name = f"{door.get('name', door['id'])} 洞口"
    op = w.add("IFCOPENINGELEMENT",
               f"{_s(ifc_guid('opening-' + door['id']))},{_ref(owner)},{_s(op_name)},$,{_s('Opening')},"
               f"{_ref(place)},{_ref(pds)},{_s(op_name)},.OPENING.")
    w.add("IFCRELVOIDSELEMENT",
          f"{_s(ifc_guid('void-' + door['id']))},{_ref(owner)},$,$,{_ref(wall_ref)},{_ref(op)}")
    return op


def export_ifc(model: Dict[str, Any], quantities: Optional[Dict[str, Any]] = None) -> str:
    """返回 Revit 友好的 IFC4 STEP 文本。"""
    qall = quantities or compute_quantities(model)
    settings = model["settings"]
    now = "2026-12-21T00:00:00"
    w = _Writer()
    person = w.add("IFCPERSON", "$,qxqafs,$,$,$,$,$,$")
    org = w.add("IFCORGANIZATION", "$,cad-building-modeler,$,$,$")
    po = w.add("IFCPERSONANDORGANIZATION", f"{_ref(person)},{_ref(org)},$")
    app = w.add("IFCAPPLICATION", f"{_ref(org)},'{EXPORT_VERSION}',$,'CAD Building Modeler')")
    owner = w.add("IFCOWNERHISTORY", f"{_ref(po)},{_ref(app)},$,.ADDED.,$,$,$,1766275200")

    # 单位
    lu = w.add("IFCSIUNIT", "$,.LENGTHUNIT.,$,.METRE.")
    au = w.add("IFCSIUNIT", "$,.AREAUNIT.,$,.SQUARE_METRE.")
    vu = w.add("IFCSIUNIT", "$,.VOLUMEUNIT.,$,.CUBIC_METRE.")
    mu = w.add("IFCSIUNIT", "$,.MASSUNIT.,$,.KILOGRAM.")
    pa = w.add("IFCSIUNIT", "$,.PLANEANGLEUNIT.,$,.RADIAN.")
    units = w.add("IFCUNITASSIGNMENT", f"({_ref(lu)},{_ref(au)},{_ref(vu)},{_ref(mu)},{_ref(pa)})")
    # 几何上下文 + Body 子上下文
    world = w.add("IFCAXIS2PLACEMENT3D", "$,$,$")
    ctx = w.add("IFCGEOMETRICREPRESENTATIONCONTEXT", f"$,'Model',3,$,{_ref(world)},$")
    body_ctx = w.add("IFCGEOMETRICREPRESENTATIONSUBCONTEXT",
                     f"'Body','Model',3,$,{_ref(world)},$,{_ref(ctx)},$,.MODEL_VIEW.,$")

    proj_name = model.get("meta", {}).get("project", "建筑算量模型") or "建筑算量模型"
    proj = w.add("IFCPROJECT", f"{_s(ifc_guid('project'))},{_ref(owner)},{_s(proj_name)},"
                 f"{_s('cad-building-modeler v' + EXPORT_VERSION + '；' + str(settings.get('quota_basis', '')))},$,{_s(proj_name)},"
                 f"$,({_ref(ctx)}),{_ref(units)})")
    # 场地/建筑/楼层
    site_pl, _ = _add_placement(w, (0.0, 0.0, 0.0))
    site = w.add("IFCSITE", f"{_s(ifc_guid('site'))},{_ref(owner)},'Site',$,$,{_ref(site_pl)},$,"
                 f"$,'ELEMENT',$, $,$,$,$")
    bldg_pl, _ = _add_placement(w, (0.0, 0.0, 0.0))
    building = w.add("IFCBUILDING", f"{_s(ifc_guid('building'))},{_ref(owner)},{_s(proj_name)},"
                     f"{_s('cad-building-modeler 自动生成；Revit/广联达桥接')},$,{_ref(bldg_pl)},$,$,'ELEMENT',0.,0.,$")
    w.add("IFCRELAGGREGATES", f"{_s(ifc_guid('rel-proj-site'))},{_ref(owner)},$,$,{_ref(proj)},({_ref(site)})")
    w.add("IFCRELAGGREGATES", f"{_s(ifc_guid('rel-site-bldg'))},{_ref(owner)},$,$,{_ref(site)},({_ref(building)})")

    storey_place: Dict[str, int] = {}
    storey_entities: Dict[str, int] = {}
    storey_names: Dict[str, str] = {}
    for s in model["storeys"]:
        pl, _ = _add_placement(w, (0.0, 0.0, float(s.get("elevation", 0.0))), parent=bldg_pl)
        storey_place[s["id"]] = pl
        typ = ".BASEMENT." if float(s.get("elevation", 0.0)) < 0 else ".STOREY."
        st = w.add("IFCBUILDINGSTOREY", f"{_s(ifc_guid('storey-' + s['id']))},{_ref(owner)},{_s(s['name'])},$,{_s(s['id'])},"
                   f"{_ref(pl)},$,{_s(s.get('name', ''))},{typ},{_num(float(s.get('elevation', 0.0)))})")
        storey_entities[s["id"]] = st
        storey_names[s["id"]] = s.get("name", s["id"])
    w.add("IFCRELAGGREGATES", f"{_s(ifc_guid('rel-bldg-storeys'))},{_ref(owner)},$,$,{_ref(building)},(" +
          ",".join(_ref(storey_entities[s["id"]]) for s in model["storeys"]) + "))")

    contained_by_storey: Dict[str, List[int]] = {s["id"]: [] for s in model["storeys"]}
    element_refs: Dict[str, int] = {}
    element_by_id: Dict[str, Dict[str, Any]] = {}
    material_refs: Dict[str, List[int]] = {}
    type_refs: Dict[str, List[int]] = {}
    type_meta: Dict[str, Tuple[str, str, str]] = {}
    system_refs: Dict[str, List[int]] = {}
    system_pre: Dict[str, str] = {}
    for e in model["elements"]:
        k = e["kind"]
        g = e["geometry"]
        eid = e["id"]
        q = qall["by_element"].get(eid, {})
        rep_place, pds = (None, None)
        if k in {"pipe", "conduit"}:
            pts = [(g["x1"], g["y1"], g.get("z1", 0.0)), (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))]
            # v2.7：管道三维实体按外径建模（无外径时退回公称直径），立管为 z1→z2 竖向圆柱
            dia_mm = float(g.get("outer_diameter_mm") or g.get("diameter_mm", 100.0 if k == "pipe" else 20.0))
            dia = dia_mm / 1000.0
            rep_place, pds = _add_swept_disk(w, body_ctx, pts, max(dia / 2.0, 0.005))
        else:
            geo = _rect_geometry(e)
            if geo.get("shape") == "circle":
                rep_place, pds = _add_circle_solid(w, body_ctx, geo["origin"], geo["axis"], geo["refdir"],
                                                   geo["radius"], geo["depth"])
            elif geo.get("shape") == "rect":
                rep_place, pds = _add_rect_solid(w, body_ctx, geo["origin"], geo["axis"], geo["refdir"],
                                                 geo["xdim"], geo["ydim"], geo["depth"])
        ent_type = _entity_type(e)
        pre = _predefined(e)
        type_name = _revit_type_name(e)
        desc_parts = [str(e.get("source", {}).get("title", "")), f"GlodonCategory={e['category']}", f"Storey={storey_names.get(e['storey'], e['storey'])}"]
        if e.get("system"):
            desc_parts.append(f"System={e['system']}")
        desc = "；".join(x for x in desc_parts if x)
        base = (f"{_s(ifc_guid('el-' + eid))},{_ref(owner)},{_s(type_name)},{_s(desc)},{_s(e['category'])},"
                f"{_ref(rep_place) if rep_place else '$'},{_ref(pds) if pds else '$'},{_s(e.get('name', eid))}")
        if ent_type == "IFCDOOR":
            args = base + f",{_num(g['height'])},{_num(g['width'])},{pre},.NOTDEFINED.,$"
        elif ent_type == "IFCWINDOW":
            args = base + f",{_num(g['height'])},{_num(g['width'])},{pre},.NOTDEFINED.,$"
        elif ent_type == "IFCPILE":
            args = base + f",{pre},.NOTDEFINED."
        else:
            args = base + f",{pre}"
        eid_ref = w.add(ent_type, args)
        element_refs[eid] = eid_ref
        element_by_id[eid] = e
        contained_by_storey[e["storey"]].append(eid_ref)

        # 材料
        mat = _material_name(e)
        material_refs.setdefault(mat, []).append(eid_ref)

        # 类型定义（Revit 中尽量生成带中文构件类型名的 Family/Type）
        tkey = f"{ent_type}|{type_name}|{pre}"
        type_refs.setdefault(tkey, []).append(eid_ref)
        type_meta.setdefault(tkey, (ent_type, type_name, pre))

        # 机电系统
        if e.get("system"):
            sysname = str(e["system"]).strip()
            if sysname:
                system_refs.setdefault(sysname, []).append(eid_ref)
                system_pre.setdefault(sysname, _system_predefined(sysname))

        # 属性集
        rb = e.get("rebar") or {}
        rebar_txt = civil_rules.rebar_summary_text(rb) or "；".join(f"{k2}:{v2}" for k2, v2 in rb.items() if v2)
        props = [
            ("GlodonCategory", e["category"]),
            ("GlodonDiscipline", e["discipline"]),
            ("GlodonSystem", e.get("system", "")),
            ("RevitTypeName", type_name),
            ("StoreyId", e["storey"]),
            ("StoreyName", storey_names.get(e["storey"], e["storey"])),
            ("ConcreteGrade", e.get("concrete_grade", "")),
            ("ConcreteDurability", e.get("concrete_durability", "")),
            ("ConcreteType", e.get("concrete_type", "")),
            ("ConcreteMix", e.get("concrete_mix", "")),
            ("ConcreteGradeSource", e.get("concrete_grade_source", "")),
            ("ConcreteCover_mm", str(e.get("concrete_cover_mm", "") if e.get("concrete_cover_mm") is not None else "")),
            ("WallMemberType", e.get("wall_member_type", "")),
            ("RebarLongitudinalGrade", ",".join(rb.get("bar_grades") or []) if isinstance(rb.get("bar_grades"), list) else str(rb.get("longitudinal_grade", ""))),
            ("RebarStirrupGrade", rb.get("stirrup_grade", "")),
            ("RebarTieGrade", rb.get("tie_grade", "")),
            ("Material", mat),
            ("RebarSummary", rebar_txt),
            ("SourceSheet", str(e.get("source", {}).get("sheet", ""))),
            ("SourceTitle", str(e.get("source", {}).get("title", ""))),
            ("Confidence", str(e.get("confidence", ""))),
            ("ExportNote", "Revit：文件→打开→IFC；再用广联达BIM算量/Revit to GFC for GQI导出GFC。"),
        ]
        if k in {"pipe", "conduit", "valve"}:
            extra = [
                ("Subsystem", e.get("subsystem", "")),
                ("PipeType", e.get("pipe_type", "")),
                ("Connection", e.get("connection", "")),
                ("DiameterLabel", g.get("diameter_label", "")),
                ("DN_mm", str(g.get("dn_mm", g.get("diameter_mm", "")))),
                ("OuterDiameter_mm", str(g.get("outer_diameter_mm", ""))),
                ("WallThickness_mm", str(g.get("wall_thickness_mm", ""))),
                ("IsRiser", "是" if e.get("is_riser") else ""),
                ("RiserBaseZ", str(e.get("riser_base_z", "")) if e.get("is_riser") else ""),
                ("RiserTopZ", str(e.get("riser_top_z", "")) if e.get("is_riser") else ""),
                ("RiserHeight_m", str(e.get("riser_height_m", "")) if e.get("is_riser") else ""),
                ("SpansStoreys", "/".join(e.get("spans_storeys") or []) if e.get("is_riser") else ""),
                ("ConduitType", e.get("conduit_type", "")),
                ("Wires", str(g.get("wires", "")) if k == "conduit" else ""),
            ]
            props.extend(extra)
        _add_pset(w, owner, eid_ref, props)
        _add_quantities(w, owner, eid_ref, q)
        # 钢筋实体（v2.8：柱角筋/B边/H边纵筋、复合箍、节点区箍筋、拉筋；剪力墙分布筋+拉筋；梁纵筋）
        try:
            bar_refs = _rebar_entities(w, owner, body_ctx, e)
            for bar_ref, bar_grade in bar_refs:
                contained_by_storey[e["storey"]].append(bar_ref)
                material_refs.setdefault(f"{bar_grade} 钢筋", []).append(bar_ref)
        except Exception:
            pass

    # 类型关系
    for tkey, refs in type_refs.items():
        ent_type, type_name, pre = type_meta[tkey]
        type_id = _add_type(w, owner, ent_type, type_name, pre, type_name)
        w.add("IFCRELDEFINESBYTYPE",
              f"{_s(ifc_guid('reltype-' + tkey))},{_ref(owner)},$,$,(" + ",".join(_ref(r) for r in refs) + f"),{_ref(type_id)})")

    # 材料关系
    for mat, refs in material_refs.items():
        mat_id = w.add("IFCMATERIAL", f"{_s(mat)},$,$")
        w.add("IFCRELASSOCIATESMATERIAL",
              f"{_s(ifc_guid('matrel-' + mat))},{_ref(owner)},$,$,(" + ",".join(_ref(r) for r in refs) + f"),{_ref(mat_id)})")

    # 机电系统分组（IfcDistributionSystem）
    for sysname, refs in system_refs.items():
        pre = system_pre.get(sysname, ".NOTDEFINED.")
        sys_id = w.add("IFCDISTRIBUTIONSYSTEM",
                       f"{_s(ifc_guid('system-' + sysname))},{_ref(owner)},{_s(sysname + '系统')},"
                       f"{_s('由 CAD 模型自动分组')},$,$,{pre}")
        w.add("IFCRELASSIGNSTOGROUP",
              f"{_s(ifc_guid('sysrel-' + sysname))},{_ref(owner)},$,$,(" +
              ",".join(_ref(r) for r in refs) + f"),$,{_ref(sys_id)})")

    # 门窗洞口：宿主墙真实开洞（Revit 打开后可见洞口）
    for eid, e in element_by_id.items():
        if e["kind"] not in {"door", "window"}:
            continue
        host_id = e["geometry"].get("host_id")
        if not host_id or host_id not in element_refs:
            continue
        host = element_by_id.get(host_id)
        if not host or host["kind"] != "wall":
            continue
        try:
            _add_wall_opening(w, owner, body_ctx, e, host, element_refs[host_id])
        except Exception:
            pass

    for sid, refs in contained_by_storey.items():
        if not refs:
            continue
        w.add("IFCRELCONTAINEDINSPATIALSTRUCTURE", f"{_s(ifc_guid('rel-contained-' + sid))},{_ref(owner)},$,$,(" +
              ",".join(_ref(r) for r in refs) + f"),{_ref(storey_entities[sid])})")

    header = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('ViewDefinition [CoordinationView_V2.0]'),'2;1');",
        f"FILE_NAME('building_model.ifc','{now}',('cad-building-modeler'),('qxqafs'),'cad-building-modeler {EXPORT_VERSION}','Python','');",
        "FILE_SCHEMA(('IFC4'));",
        "ENDSEC;",
        "DATA;",
    ]
    footer = ["ENDSEC;", "END-ISO-10303-21;"]
    return "\n".join(header + w.lines + footer) + "\n"