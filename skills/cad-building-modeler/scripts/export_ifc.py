#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_ifc.py — 将参数化模型导出为 IFC4（建筑/结构/钢筋/机电 + 工程量属性），v2.0.0

说明：
  - IFC 是通用中间模型：可被 Revit / BIMMAKE / BIMvision / BlenderBIM 等打开；
  - 广联达 GTJ/GQI 不直接导入 IFC，需用官方路径：
        本项目 IFC → Revit/BIMMAKE 打开并另存/导出 GFC(gfc2) → GTJ 导入 GFC
    或者直接使用本插件输出的广联达分层 DXF 在 GTJ/GQI 中识别建模。
  - 每个构件写入 Pset_Glodon（广联达构件类别、来源图纸）与 IfcElementQuantity（体积/模板/钢筋重量等）。
"""
from __future__ import annotations

import math
import uuid
from typing import Any, Dict, List, Optional, Tuple

from model_schema import KIND_CN, segment_length_2d, segment_length_3d
from quantities import compute_quantities, parse_main_bars

IFC_NS = uuid.UUID("7d2f3c1e-5b7a-4c11-9e3a-2f6c8a1b4d5e")
IFC_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def ifc_guid(key: str) -> str:
    h = uuid.uuid5(IFC_NS, key).hex
    n = int(h, 16)
    out = []
    for _ in range(22):
        out.append(IFC_CHARSET[n & 63])
        n >>= 6
    return "".join(reversed(out))


def _s(v: Any) -> str:
    """IFC STEP 字符串转义。"""
    if v is None:
        return "$"
    s = str(v).replace("\\", "\\\\").replace("'", "''")
    s = s.replace("\r", "\\X\\0D").replace("\n", "\\X\\0A")
    return "'" + s + "'"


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


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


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
    """沿 local Z 拉伸矩形，返回 (placement_id, representation_id)。"""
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
    """用 IfcSweptDiskSolid 表示钢筋/管道；points 为世界坐标，构件放置为全局原点。"""
    place, _ = _add_placement(w, (0.0, 0.0, 0.0), parent=parent_place)
    pids = [w.add("IFCCARTESIANPOINT", _pt(p)) for p in points]
    poly = w.add("IFCPOLYLINE", "(" + ",".join(_ref(p) for p in pids) + ")")
    swept = w.add("IFCSWEPTDISKSOLID", f"{_ref(poly)},{_num(radius)},$,$,$")
    rep = w.add("IFCSHAPEREPRESENTATION", f"{_ref(ctx)},'Body','SweptSolid',({_ref(swept)})")
    pds = w.add("IFCPRODUCTDEFINITIONSHAPE", f"$,$,({_ref(rep)})")
    return place, pds


def _rect_geometry(e: Dict[str, Any]) -> Dict[str, Any]:
    """为 IFC 计算 (origin, axis, refdir, xdim, ydim, depth, shape)。"""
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
        return dict(origin=(g["x1"], g["y1"], g.get("z1", 0.0)), axis=ax, refdir=up,
                    xdim=g["height"], ydim=g["width"], depth=L, shape="rect")
    if k == "wall":
        L = segment_length_2d(g)
        dx, dy = g["x2"] - g["x1"], g["y2"] - g["y1"]
        ax = _unit_vec(dx, dy, 0.0)
        return dict(origin=(g["x1"], g["y1"], g.get("bottom_z", 0.0)), axis=ax, refdir=up,
                    xdim=g.get("height", 3.6), ydim=g.get("thickness", 0.2), depth=L, shape="rect")
    if k in {"slab", "stair"}:
        return dict(origin=(g["x"] + g["width"] / 2.0, g["y"] + g["depth"] / 2.0, g.get("z", 0.0)),
                    axis=up, refdir=(1.0, 0.0, 0.0), xdim=g["width"], ydim=g["depth"],
                    depth=g["thickness"], shape="rect")
    if k in {"door", "window"}:
        ang = math.radians(g.get("angle_deg", 0.0))
        ax = _unit_vec(math.cos(ang), math.sin(ang), 0.0)
        w = g["width"]
        origin = (g["x"] - w / 2.0 * ax[0], g["y"] - w / 2.0 * ax[1], g.get("z", 0.0))
        return dict(origin=origin, axis=ax, refdir=up,
                    xdim=g["height"], ydim=g.get("thickness", 0.04), depth=w, shape="rect")
    if k == "duct":
        L = segment_length_3d(g)
        dx, dy, dz = g["x2"] - g["x1"], g["y2"] - g["y1"], g.get("z2", g.get("z1", 0.0)) - g.get("z1", 0.0)
        ax = _unit_vec(dx, dy, dz)
        return dict(origin=(g["x1"], g["y1"], g.get("z1", 0.0)), axis=ax, refdir=up,
                    xdim=g.get("height_mm", 400.0) / 1000.0, ydim=g.get("width_mm", 800.0) / 1000.0,
                    depth=L, shape="rect")
    if k == "cable_tray":
        L = segment_length_3d(g)
        dx, dy, dz = g["x2"] - g["x1"], g["y2"] - g["y1"], g.get("z2", g.get("z1", 0.0)) - g.get("z1", 0.0)
        ax = _unit_vec(dx, dy, dz)
        return dict(origin=(g["x1"], g["y1"], g.get("z1", 0.0)), axis=ax, refdir=up,
                    xdim=g.get("height_mm", 100.0) / 1000.0, ydim=g.get("width_mm", 300.0) / 1000.0,
                    depth=L, shape="rect")
    return {}


_ENTITY_TYPE = {
    "footing": "IFCFOOTING", "pile_cap": "IFCFOOTING", "pile": "IFCPILE",
    "column": "IFCCOLUMN", "beam": "IFCBEAM", "slab": "IFCSLAB", "wall": "IFCWALL",
    "stair": "IFCSTAIR", "door": "IFCDOOR", "window": "IFCWINDOW",
    "duct": "IFCDUCTSEGMENT", "cable_tray": "IFCCABLECARRIERSEGMENT",
    "equipment": "IFCBUILDINGELEMENTPROXY", "valve": "IFCBUILDINGELEMENTPROXY",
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
    if k == "duct":
        return ".RIGIDSEGMENT."
    if k == "cable_tray":
        return ".CABLETRAYSEGMENT."
    if k == "equipment":
        return ".NOTDEFINED."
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


def _rebar_entities(w: _Writer, owner: int, ctx: int, e: Dict[str, Any], storey_rel_list: List[int]) -> List[int]:
    """为柱、梁生成主要纵筋的 IfcReinforcingBar 实体（直观显示，不代替钢筋翻样）。"""
    k = e["kind"]
    g = e["geometry"]
    rb = e.get("rebar") or {}
    bars = []
    if k == "column":
        groups = parse_main_bars(rb.get("main"))
        if not groups:
            return []
        # 仅取第一组纵筋用于三维展示，数量多时按周边均匀布点（最多 12 根）
        grp = groups[0]
        d = grp["diameter_mm"] / 1000.0
        b, h, H = g["width"], g["depth"], g["height"]
        cover = 0.04
        cnt = min(grp["count"], 12)
        pts = []
        # 沿矩形截面周边均匀布点
        per = 2 * (max(b - 2 * cover, 0.05) + max(h - 2 * cover, 0.05))
        cx, cy = g["x"], g["y"]
        x0, y0 = cx - b / 2 + cover, cy - h / 2 + cover
        bw, hh = max(b - 2 * cover, 0.05), max(h - 2 * cover, 0.05)
        for i in range(cnt):
            s = per * i / cnt
            if s <= bw:
                px, py = x0 + s, y0
            elif s <= bw + hh:
                px, py = x0 + bw, y0 + (s - bw)
            elif s <= 2 * bw + hh:
                px, py = x0 + bw - (s - bw - hh), y0 + hh
            else:
                px, py = x0, y0 + hh - (s - 2 * bw - hh)
            z0, z1 = g.get("z", 0.0) + cover, g.get("z", 0.0) + H - cover
            bars.append((f"{e['id']}-MAIN-{i+1}", [(px, py, z0), (px, py, z1)], d, z1 - z0))
    elif k == "beam":
        L = segment_length_2d(g)
        dx, dy = g["x2"] - g["x1"], g["y2"] - g["y1"]
        ux, uy = (dx / L, dy / L) if L > 1e-9 else (1.0, 0.0)
        nx, ny = -uy, ux
        b, h = g["width"], g["height"]
        cover = 0.04
        for key, zfrac in (("top", 1.0 - 0.0), ("bottom", 0.0)):
            groups = parse_main_bars(rb.get(key))
            if not groups:
                continue
            grp = groups[0]
            d = grp["diameter_mm"] / 1000.0
            cnt = min(grp["count"], 6)
            for i in range(cnt):
                off = (i - (cnt - 1) / 2.0) * (b - 2 * cover) / max(cnt, 1) if cnt > 1 else 0.0
                if key == "top":
                    z = g.get("z1", 0.0) + h - cover
                else:
                    z = g.get("z1", 0.0) + cover
                p1 = (g["x1"] + nx * off + ux * cover, g["y1"] + ny * off + uy * cover, z)
                p2 = (g["x2"] + nx * off - ux * cover, g["y2"] + ny * off - uy * cover, z)
                bars.append((f"{e['id']}-{key.upper()}-{i+1}", [p1, p2], d, max(math.dist(p1, p2), 0.01)))
    out = []
    for tag, pts, d, blen in bars:
        place, pds = _add_swept_disk(w, ctx, pts, d / 2.0)
        area = math.pi * (d / 2.0) ** 2
        ent = w.add("IFCREINFORCINGBAR",
                    f"{_s(ifc_guid('rebar-' + tag))},{_ref(owner)},{_s('纵筋')},$,{_s('Rebar')},{_ref(place)},{_ref(pds)},{_s(tag)},{_s('HRB400')},"
                    f"{_num(d)},{_num(area)},{_num(blen)},.MAIN.,$")
        out.append(ent)
    return out


def export_ifc(model: Dict[str, Any], quantities: Optional[Dict[str, Any]] = None) -> str:
    """返回 IFC4 STEP 文本。"""
    qall = quantities or compute_quantities(model)
    settings = model["settings"]
    now = "2026-12-21T00:00:00"
    w = _Writer()
    person = w.add("IFCPERSON", "$,qxqafs,$,$,$,$,$,$")
    org = w.add("IFCORGANIZATION", "$,cad-building-modeler,$,$,$")
    po = w.add("IFCPERSONANDORGANIZATION", f"{_ref(person)},{_ref(org)},$")
    app = w.add("IFCAPPLICATION", f"{_ref(org)},'2.0.0',$,'CAD Building Modeler')")
    owner = w.add("IFCOWNERHISTORY", f"{_ref(po)},{_ref(app)},$,.ADDED.,$,$,$,1766275200")

    # 单位
    lu = w.add("IFCSIUNIT", "$,.LENGTHUNIT.,$,.METRE.")
    au = w.add("IFCSIUNIT", "$,.AREAUNIT.,$,.SQUARE_METRE.")
    vu = w.add("IFCSIUNIT", "$,.VOLUMEUNIT.,$,.CUBIC_METRE.")
    mu = w.add("IFCSIUNIT", "$,.MASSUNIT.,$,.KILOGRAM.")
    pa = w.add("IFCSIUNIT", "$,.PLANEANGLEUNIT.,$,.RADIAN.")
    units = w.add("IFCUNITASSIGNMENT", f"({_ref(lu)},{_ref(au)},{_ref(vu)},{_ref(mu)},{_ref(pa)})")
    # 上下文
    world = w.add("IFCAXIS2PLACEMENT3D", "$,$,$")
    ctx = w.add("IFCGEOMETRICREPRESENTATIONCONTEXT", f"$,'Model',3,$,{_ref(world)},$")

    proj = w.add("IFCPROJECT", f"{_s(ifc_guid('project'))},{_ref(owner)},{_s(model.get('meta', {}).get('project', '建筑算量模型'))},"
                 f"{_s('cad-building-modeler v2.0.0；' + str(settings.get('quota_basis', '')))},$,{_s(model.get('meta', {}).get('project', ''))},"
                 f"$,({_ref(ctx)}),{_ref(units)})")
    # 场地/建筑/楼层
    site_pl, _ = _add_placement(w, (0.0, 0.0, 0.0))
    site = w.add("IFCSITE", f"{_s(ifc_guid('site'))},{_ref(owner)},'Site',$,$,{_ref(site_pl)},$,"
                 f"$,'ELEMENT',$, $,$,$,$")
    bldg_pl, _ = _add_placement(w, (0.0, 0.0, 0.0))
    building = w.add("IFCBUILDING", f"{_s(ifc_guid('building'))},{_ref(owner)},{_s(model.get('meta', {}).get('project', '建筑'))},"
                     f"{_s('cad-building-modeler 自动生成')},$,{_ref(bldg_pl)},$,$,'ELEMENT',0.,0.,$")
    w.add("IFCRELAGGREGATES", f"{_s(ifc_guid('rel-proj-site'))},{_ref(owner)},$,$,{_ref(proj)},({_ref(site)})")
    w.add("IFCRELAGGREGATES", f"{_s(ifc_guid('rel-site-bldg'))},{_ref(owner)},$,$,{_ref(site)},({_ref(building)})")

    storey_place: Dict[str, int] = {}
    storey_entities: Dict[str, int] = {}
    for s in model["storeys"]:
        pl, _ = _add_placement(w, (0.0, 0.0, float(s.get("elevation", 0.0))), parent=bldg_pl)
        storey_place[s["id"]] = pl
        typ = ".BASEMENT." if float(s.get("elevation", 0.0)) < 0 else ".STOREY."
        st = w.add("IFCBUILDINGSTOREY", f"{_s(ifc_guid('storey-' + s['id']))},{_ref(owner)},{_s(s['name'])},$,{_s(s['id'])},"
                   f"{_ref(pl)},$,{_s(s.get('name', ''))},{typ},{_num(float(s.get('elevation', 0.0)))})")
        storey_entities[s["id"]] = st
    w.add("IFCRELAGGREGATES", f"{_s(ifc_guid('rel-bldg-storeys'))},{_ref(owner)},$,$,{_ref(building)},(" +
          ",".join(_ref(storey_entities[s["id"]]) for s in model["storeys"]) + "))")

    contained_by_storey: Dict[str, List[int]] = {s["id"]: [] for s in model["storeys"]}
    owner_hist_placeholder = owner
    for e in model["elements"]:
        k = e["kind"]
        g = e["geometry"]
        eid = e["id"]
        q = qall["by_element"].get(eid, {})
        rep_place, pds = (None, None)
        if k in {"pipe", "conduit"}:
            pts = [(g["x1"], g["y1"], g.get("z1", 0.0)), (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0)))]
            dia = g.get("diameter_mm", 100.0 if k == "pipe" else 20.0) / 1000.0
            rep_place, pds = _add_swept_disk(w, ctx, pts, max(dia / 2.0, 0.005))
        else:
            geo = _rect_geometry(e)
            if geo.get("shape") == "circle":
                rep_place, pds = _add_circle_solid(w, ctx, geo["origin"], geo["axis"], geo["refdir"],
                                                   geo["radius"], geo["depth"])
            elif geo.get("shape") == "rect":
                rep_place, pds = _add_rect_solid(w, ctx, geo["origin"], geo["axis"], geo["refdir"],
                                                 geo["xdim"], geo["ydim"], geo["depth"])
        ent_type = _ENTITY_TYPE.get(k, "IFCBUILDINGELEMENTPROXY")
        base = f"{_s(ifc_guid('el-' + eid))},{_ref(owner_hist_placeholder)},{_s(e.get('name', eid))},{_s(e.get('source', {}).get('title', ''))},{_s(e['category'])},{_ref(rep_place) if rep_place else '$'},{_ref(pds) if pds else '$'},{_s(e.get('name', eid))}"
        pre = _predefined(e)
        if ent_type == "IFCDOOR":
            args = base + f",{_num(g['height'])},{_num(g['width'])},{pre},.NOTDEFINED.,$"
        elif ent_type == "IFCWINDOW":
            args = base + f",{_num(g['height'])},{_num(g['width'])},{pre},.NOTDEFINED.,$"
        elif ent_type == "IFCPILE":
            args = base + f",{pre},.NOTDEFINED."
        else:
            args = base + f",{pre}"
        eid_ref = w.add(ent_type, args)
        contained_by_storey[e["storey"]].append(eid_ref)
        # 属性集
        rb = e.get("rebar") or {}
        rebar_txt = "；".join(f"{k2}:{v2}" for k2, v2 in rb.items() if v2)
        props = [
            ("GlodonCategory", e["category"]),
            ("GlodonDiscipline", e["discipline"]),
            ("GlodonSystem", e.get("system", "")),
            ("StoreyId", e["storey"]),
            ("ConcreteGrade", e.get("concrete_grade", "")),
            ("Material", str(e.get("material", ""))),
            ("RebarSummary", rebar_txt),
            ("SourceSheet", str(e.get("source", {}).get("sheet", ""))),
            ("SourceTitle", str(e.get("source", {}).get("title", ""))),
            ("Confidence", str(e.get("confidence", ""))),
            ("Note", "IFC is an exchange model; for GTJ/GQI import use DXF or Revit/BIMMAKE GFC path."),
        ]
        _add_pset(w, owner, eid_ref, props)
        _add_quantities(w, owner, eid_ref, q)
        # 钢筋实体（柱、梁纵筋）
        try:
            bar_refs = _rebar_entities(w, owner, ctx, e, contained_by_storey[e["storey"]])
            contained_by_storey[e["storey"]].extend(bar_refs)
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
        "FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');",
        f"FILE_NAME('building_model.ifc','{now}',('cad-building-modeler'),('qxqafs'),'cad-building-modeler 2.0.0','Python','');",
        "FILE_SCHEMA(('IFC4'));",
        "ENDSEC;",
        "DATA;",
    ]
    footer = ["ENDSEC;", "END-ISO-10303-21;"]
    return "\n".join(header + w.lines + footer) + "\n"