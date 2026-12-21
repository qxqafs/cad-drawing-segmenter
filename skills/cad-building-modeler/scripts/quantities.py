#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
quantities.py — 从参数化建筑模型计算土建/钢筋/模板/安装工程量（v2.8.0）

计算口径为“参数化估算/建模核对量”，公式全部显式写入 q["formulas"] 便于溯源：
  - 混凝土体积 V = 截面面积 × 长度/高度；墙/板扣减同楼层宿主洞口。
  - 模板面积：柱=周长×高；梁=(2×高+宽)×长；板=底面积+侧边；墙=2×长×高-洞口；基础=侧周长×高。
  - 钢筋：纵筋长度=构件长度+2×35d（锚固）；箍筋弯钩=2×11.9d，端部加密区长度：
       柱 max(0.5, H/6) 两端；梁 max(0.5, 1.5×梁高) 两端；箍筋肢数按标注 (n)。
    理论重量 kg/m = 0.00617 × d²。
  - 给排水/消防/空调水管道：长度按三维中心线；表面积按外径 π×D外×L；
    钢管重量 0.02466×(D外-t)×t×L（D外 取管材外径，不再把公称直径 DN 当外径）；
    塑料管/铸铁管不计钢管重，按材质分列。
  - 风管：展开面积 2×(宽+高)×L；镀锌钢板按 0.75mm 厚估算重量。
  - 桥架/配管：长度；配管按 wires 根数计算电线长度。
  - 设备/阀门/门窗：按数量（门窗另计面积）。
注意：以上为可配置的估算口径；最终结算应以江西省2024清单计价规范、江西省2017定额及广联达内置计算规则为准。
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import mep_rules
import civil_rules
from model_schema import (
    CATEGORY_MAP,
    KIND_CN,
    MATERIAL_DENSITY,
    segment_length_2d,
    segment_length_3d,
)

GRADE_SYMBOL = {
    "A": "HPB300", "Φ": "HPB300", "φ": "HPB300",
    "B": "HRB335",
    "C": "HRB400",
    "D": "HRB500",
    "E": "HRB400E",
}
GRADE_ALIAS = {
    "HPB300": "A", "HRB335": "B", "HRB400": "C", "HRB400E": "E", "HRB500": "D",
    "A": "A", "B": "B", "C": "C", "D": "D", "E": "E",
}
_MAIN_RE = re.compile(r"(\d+)\s*([ABCDEΦφ])\s*(\d+(?:\.\d+)?)")
_STIRRUP_RE = re.compile(r"([ABCDEΦφ])\s*(\d+(?:\.\d+)?)\s*@\s*(\d+(?:\.\d+)?)(?:\s*/\s*(\d+(?:\.\d+)?))?(?:\s*\(\s*(\d+)(?:\s*[×xX*]\s*(\d+))?\s*\))?")
GRADE_SYMBOL_REV = {"HPB300": "A", "HRB335": "B", "HRB400": "C", "HRB400E": "E", "HRB500": "D", "HRB500E": "D"}


def kg_per_m(d_mm: float, factor: float = 0.00617) -> float:
    return factor * d_mm * d_mm


def parse_main_bars(text: Optional[str]) -> List[Dict[str, Any]]:
    """解析 '4C25' / '2C25+2C20' / '4Φ25;6Φ25' 为 [{count,diameter_mm,grade,symbol}]。
    v2.8：委派 civil_rules.parse_bar_groups（支持 HRB400E 牌号 E）。
    """
    out: List[Dict[str, Any]] = []
    for g in civil_rules.parse_bar_groups(text):
        out.append({
            "count": int(g["count"]), "diameter_mm": float(g["diameter_mm"]),
            "grade": g["grade"], "symbol": GRADE_SYMBOL_REV.get(g["grade"], "C"),
        })
    return out


def parse_stirrup(text: Optional[str]) -> Optional[Dict[str, Any]]:
    """解析 'C8@100/200(2)' / 'C10@100/200(4×4)' -> grade, diameter_mm, spacing_dense_mm,
    spacing_normal_mm, legs, legs_b, legs_h, stirrup_type。"""
    sp = civil_rules.parse_stirrup_spec(text)
    if not sp:
        return None
    sp = dict(sp)
    sp["symbol"] = GRADE_SYMBOL_REV.get(sp.get("grade", "HRB400"), "C")
    sp["raw"] = str(text)
    return sp


def _bar_line(qty_kg: float, item: str, d: float, q: List[str], grade: str = "") -> Dict[str, Any]:
    return {"item": item, "diameter_mm": d, "weight_kg": round(qty_kg, 3), "steel_grade": grade}


def _add(q: Dict[str, Any], key: str, value: float) -> None:
    if value:
        q[key] = q.get(key, 0.0) + value


def _empty_q() -> Dict[str, Any]:
    return {"concrete_m3": 0.0, "formwork_m2": 0.0, "rebar_kg": 0.0, "masonry_m3": 0.0,
            "length_m": 0.0, "area_m2": 0.0, "surface_m2": 0.0, "weight_kg": 0.0, "count": 0.0,
            "formulas": [], "rebar_details": []}


def _stirrup_quantity(L: float, b: float, h: float, st: Dict[str, Any], dense_each: float,
                      cover_m: float, settings: Dict[str, Any]) -> Tuple[float, float, int, List[str]]:
    """返回 (总长 m, 重量 kg, 根数, 公式)。
    v2.8：支持复合箍 `(4×4)` 内肢展开：外箍 2×(内b+内h)+2×11.9d + (b肢-2)×内b + (h肢-2)×内h。
    """
    sp_d = max(st["spacing_dense_mm"] / 1000.0, 1e-6)
    sp_n = max(st["spacing_normal_mm"] / 1000.0, 1e-6)
    dense = min(dense_each, max(L / 2.0, 0.0))
    n_dense = math.floor(dense / sp_d + 1e-9) + 1 if dense > 0 else 0
    mid_len = max(L - 2 * dense, 0.0)
    n_mid = max(math.ceil(mid_len / sp_n - 1e-9) - 1, 0) if mid_len > sp_n - 1e-9 else 0
    n_total = 2 * n_dense + n_mid
    d = st["diameter_mm"]
    hook = 2 * settings["stirrup_hook_factor"] * d / 1000.0
    inner_b = max(b - 2 * cover_m, 0.0)
    inner_h = max(h - 2 * cover_m, 0.0)
    legs = int(st.get("legs", 2) or 2)
    legs_b = st.get("legs_b")
    legs_h = st.get("legs_h")
    if legs_b and legs_h and (int(legs_b) > 2 or int(legs_h) > 2):
        extra = max(int(legs_b) - 2, 0) * inner_b + max(int(legs_h) - 2, 0) * inner_h
        legs_desc = f"{int(legs_b)}×{int(legs_h)}复合箍"
        extra_formula = f"+({int(legs_b)}-2)×{inner_b:.3f}+({int(legs_h)}-2)×{inner_h:.3f}"
    else:
        extra = max(legs - 2, 0) * max(inner_b, inner_h)
        legs_desc = f"{legs}肢箍"
        extra_formula = f"+({legs}-2)×max(内b,内h)={extra:.3f}" if legs > 2 else ""
    single = 2 * (inner_b + inner_h) + hook + extra
    total_len = single * n_total
    weight = total_len * kg_per_m(d, settings["rebar_kg_per_m_factor"])
    grade = st.get("grade", "HRB400")
    formula = (f"箍筋 {grade} d={d:g}@{st['spacing_dense_mm']:g}/{st['spacing_normal_mm']:g}（{legs_desc}："
               f"加密区每端{dense:.2f}m共{n_dense}根×2 + 中部{n_mid}根 = {n_total}根；"
               f"单根=2×({inner_b:.3f}+{inner_h:.3f})+2×11.9d{extra_formula}={single:.3f}m；"
               f"总长={total_len:.3f}m×{kg_per_m(d, settings['rebar_kg_per_m_factor']):.4f}kg/m={weight:.2f}kg")
    return total_len, weight, n_total, [formula]


def quantities_for_element(e: Dict[str, Any], settings: Dict[str, Any],
                           openings_by_host: Dict[str, List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """计算单个构件工程量；返回含 formulas 的 dict。"""
    openings_by_host = openings_by_host or {}
    q = _empty_q()
    g = e["geometry"]
    kind = e["kind"]
    cat = e["category"]
    rb = e.get("rebar") or {}
    cover = (e.get("concrete_cover_mm") or settings.get("concrete_cover_mm", 25)) / 1000.0
    kpm = lambda d: kg_per_m(d, settings.get("rebar_kg_per_m_factor", 0.00617))
    concrete_grade = e.get("concrete_grade", "") or "C30"
    seismic_level = settings.get("seismic_level", "")

    def anchor_factor(steel_grade: str, diameter_mm: float) -> int:
        return civil_rules.anchorage_factor(concrete_grade, steel_grade or "HRB400", diameter_mm,
                                            seismic_level, settings)

    anchor_f = anchor_factor("HRB400", 25)  # 仅用于旧公式兼容；v2.8 各钢筋按牌号/直径逐组取锚固
    q["concrete_grade"] = e.get("concrete_grade", "")
    q["concrete_type"] = e.get("concrete_type", "")
    q["concrete_durability"] = e.get("concrete_durability", "")
    q["concrete_grade_source"] = e.get("concrete_grade_source", "")
    q["concrete_cover_mm"] = e.get("concrete_cover_mm", settings.get("concrete_cover_mm", 25))

    if kind == "column":
        b, h, H = g["width"], g["depth"], g["height"]
        V = b * h * H
        q["concrete_m3"] = V
        q["formwork_m2"] = 2 * (b + h) * H
        q["length_m"] = H
        q["formulas"].append(f"柱混凝土 V={b}×{h}×{H}={V:.3f}m³；模板=(2×({b}+{h}))×{H}={q['formwork_m2']:.3f}m²")
        _rebar_column(e, q, settings, cover, anchor_factor, kpm)
    elif kind in {"footing", "pile_cap"}:
        b, d, h = g["width"], g["depth"], g["height"]
        V = b * d * h
        q["concrete_m3"] = V
        q["formwork_m2"] = 2 * (b + d) * h
        q["formulas"].append(f"{cat}混凝土 V={b}×{d}×{h}={V:.3f}m³；模板=2×({b}+{d})×{h}={q['formwork_m2']:.3f}m²")
        _rebar_footing(e, q, settings, cover, kpm)
    elif kind == "pile":
        dia = g.get("diameter", g.get("width", 0.5))
        h = g["height"]
        V = math.pi * (dia / 2) ** 2 * h
        q["concrete_m3"] = V
        q["formwork_m2"] = 0.0  # 灌注桩成孔按长度，不另计模板
        q["length_m"] = h
        q["formulas"].append(f"桩混凝土 V=π×({dia}/2)²×{h}={V:.3f}m³（成孔长度 {h}m）")
    elif kind == "beam":
        L = segment_length_2d(g)
        b, h = g["width"], g["height"]
        V = b * h * L
        q["concrete_m3"] = V
        q["formwork_m2"] = (2 * h + b) * L
        q["length_m"] = L
        q["formulas"].append(f"梁混凝土 V={b}×{h}×{L:.3f}={V:.3f}m³；模板=(2×{h}+{b})×{L:.3f}={q['formwork_m2']:.3f}m²")
        _rebar_beam(e, q, settings, cover, anchor_factor, kpm)
    elif kind == "slab":
        w, d, t = g["width"], g["depth"], g["thickness"]
        A = w * d
        q["concrete_m3"] = A * t
        q["formwork_m2"] = A + 2 * (w + d) * t
        q["area_m2"] = A
        q["formulas"].append(f"板混凝土 V={w}×{d}×{t}={A*t:.3f}m³；模板={A:.3f}+2×({w}+{d})×{t}={q['formwork_m2']:.3f}m²")
        _rebar_slab(e, q, settings, anchor_factor, kpm)
    elif kind == "stair":
        w, d, t = g["width"], g["depth"], g["thickness"]
        A = w * d
        q["concrete_m3"] = A * t
        q["formwork_m2"] = A + 2 * (w + d) * t
        q["area_m2"] = A
        q["formulas"].append(f"楼梯混凝土(按板式) V={w}×{d}×{t}={A*t:.3f}m³；水平投影面积={A:.3f}m²")
        _rebar_slab(e, q, settings, anchor_factor, kpm, default_bottom="C10@150", default_top=None)
    elif kind == "wall":
        L = segment_length_2d(g)
        H = g.get("height", 3.6)
        t = g.get("thickness", 0.2)
        opens = openings_by_host.get(e["id"], [])
        open_area = sum(o["geometry"].get("width", 0) * o["geometry"].get("height", 0) for o in opens)
        V = max(L * H - open_area, 0.0) * t
        q["concrete_m3"] = V
        q["formwork_m2"] = max(2 * L * H - 2 * open_area, 0.0)
        q["length_m"] = L
        q["area_m2"] = max(L * H - open_area, 0.0)
        is_masonry = cat == "砌体墙" or e.get("material") == "masonry"
        if is_masonry:
            q["concrete_m3"] = 0.0
            q["masonry_m3"] = V
        q["formulas"].append(
            f"墙{'砌体' if is_masonry else '混凝土'} V=({L:.3f}×{H}-洞口面积{open_area:.3f})×{t}={V:.3f}m³；"
            f"模板/抹灰面积=2×{L:.3f}×{H}-2×{open_area:.3f}={q['formwork_m2']:.3f}m²"
            + (f"；扣减宿主洞口 {len(opens)} 个" if opens else ""))
        if not is_masonry:
            _rebar_wall(e, q, settings, cover, anchor_factor, kpm)
    elif kind in {"door", "window"}:
        w, h = g["width"], g["height"]
        q["count"] = 1.0
        q["area_m2"] = w * h
        q["formulas"].append(f"{cat} {w}×{h}={w*h:.3f}m²，1 樘")
    elif kind == "pipe":
        L = segment_length_3d(g)
        dn = float(g.get("diameter_mm", 100.0) or 100.0)
        label = mep_rules.spec_label(e)
        outer = g.get("outer_diameter_mm")
        th = g.get("wall_thickness_mm")
        # 兼容未规范化模型：按系统/管径标注回算外径、壁厚与连接方式
        if outer is None:
            attrs = mep_rules.resolve_pipe_attributes(e.get("system", ""), e.get("subsystem", ""), label)
            if attrs:
                outer = attrs.get("outer_diameter_mm")
                if th is None:
                    th = attrs.get("wall_thickness_mm")
        outer_f = float(outer or dn)
        q["length_m"] = L
        q["surface_m2"] = math.pi * outer_f / 1000.0 * L
        q["count"] = 1.0
        q["pipe_type"] = e.get("pipe_type") or e.get("material_cn") or e.get("material", "")
        q["connection"] = e.get("connection", "")
        q["diameter_label"] = label
        q["is_riser"] = bool(mep_rules.is_riser(e))
        mat = str(e.get("material", "steel"))
        mg = str(e.get("material_group") or "")
        is_steel = mg in ("steel", "steel_galvanized", "steel_plastic") or (
            not mg and any(k in mat.lower() for k in ("steel", "钢", "镀锌")))
        if is_steel:
            th_f = float(th if th is not None else settings.get("steel_pipe_thickness_mm", 3.0))
            wgt = 0.02466 * (outer_f - th_f) * th_f * L
            q["weight_kg"] = wgt
            q["formulas"].append(
                f"{cat} {label}（{q['pipe_type']}，{q['connection']}）：长度 L={L:.3f}m；"
                f"外径D={outer_f:g}mm、壁厚t={th_f:g}mm（DN{dn:g}）；"
                f"表面积 π×{outer_f/1000:.4f}×{L:.3f}={q['surface_m2']:.3f}m²；"
                f"钢管重 0.02466×({outer_f:g}-{th_f:g})×{th_f:g}×{L:.3f}={wgt:.2f}kg")
        else:
            q["formulas"].append(
                f"{cat} {label}（{q['pipe_type']}，{q['connection']}）：长度 L={L:.3f}m；"
                f"外径D={outer_f:g}mm；表面积 π×{outer_f/1000:.4f}×{L:.3f}={q['surface_m2']:.3f}m²；"
                f"非钢管按{mg or mat}不计钢管重")
    elif kind == "duct":
        L = segment_length_3d(g)
        w = g.get("width_mm", 800.0) / 1000.0
        h = g.get("height_mm", 400.0) / 1000.0
        A = 2 * (w + h) * L
        th = g.get("thickness_mm", 0.75)
        wgt = A * th / 1000.0 * 7850.0
        q["length_m"] = L
        q["area_m2"] = A
        q["surface_m2"] = A
        q["weight_kg"] = wgt
        q["count"] = 1.0
        q["formulas"].append(f"{cat} {w*1000:g}×{h*1000:g}×{L:.3f}m；展开面积=2×({w}+{h})×{L:.3f}={A:.3f}m²；"
                             f"钢板重={A:.3f}×{th:g}mm×7850={wgt:.2f}kg")
    elif kind == "cable_tray":
        L = segment_length_3d(g)
        w = g.get("width_mm", 300.0)
        h = g.get("height_mm", 100.0)
        q["length_m"] = L
        q["count"] = 1.0
        q["formulas"].append(f"{cat} {w:g}×{h:g}，L={L:.3f}m")
        if g.get("weight_kg_per_m"):
            q["weight_kg"] = L * g["weight_kg_per_m"]
    elif kind == "conduit":
        L = segment_length_3d(g)
        D = g.get("diameter_mm", 20.0)
        wires = g.get("wires", 3)
        label = mep_rules.spec_label(e)
        ctype = e.get("conduit_type") or g.get("conduit_type") or "PC"
        ctcn = e.get("material_cn") or ""
        q["length_m"] = L
        q["count"] = 1.0
        q["conduit_type"] = ctype
        q["connection"] = e.get("connection", "")
        q["formulas"].append(f"{cat} {label}{('（' + ctcn + '）') if ctcn else ''}，L={L:.3f}m；"
                             f"穿线 {wires}×{L:.3f}={wires*L:.3f}m")
        q["wire_length_m"] = wires * L
    elif kind == "equipment":
        q["count"] = 1.0
        gdim = f"{g.get('width', 0)}×{g.get('depth', 0)}×{g.get('height', 0)}m"
        q["formulas"].append(f"{cat}设备 {e.get('name')} 外形 {gdim}，1 台/套")
        if g.get("weight_kg"):
            q["weight_kg"] = float(g["weight_kg"])
    elif kind == "valve":
        q["count"] = 1.0
        q["formulas"].append(f"{cat} {e.get('name')} 1 个")
    q["unit_weight_kg"] = round(q["rebar_kg"] + q.get("weight_kg", 0.0), 3)
    return q


def _anchor_note(concrete_grade: str, steel_grade: str, d: float, settings: Dict[str, Any], af: int) -> str:
    return (f"{concrete_grade}/{steel_grade} d={d:g}，抗震等级“{settings.get('seismic_level') or '未注明(按非抗震 lab)'}”，"
            f"锚固系数={af}d（22G101-1 查表）")


def _rebar_column(e, q, settings, cover, anchor_factor, kpm):
    rb = e.get("rebar") or {}
    H = e["geometry"]["height"]
    b, h = e["geometry"]["width"], e["geometry"]["depth"]
    concrete_grade = e.get("concrete_grade", "") or "C30"
    main_txt = rb.get("main") or rb.get("longitudinal")
    total_w = 0.0
    for grp in parse_main_bars(main_txt):
        d = grp["diameter_mm"]
        af = anchor_factor(grp["grade"], d)
        single = H + 2 * af * d / 1000.0
        w = grp["count"] * single * kpm(d)
        total_w += w
        q["rebar_details"].append(_bar_line(w, f"纵筋 {grp['count']}{grp['symbol']}{d:g}", d, q["formulas"], grp["grade"]))
        q["formulas"].append(f"柱纵筋 {grp['count']}{grp['grade']} d={d:g}：单根 H+2×{af}d={single:.3f}m；"
                             f"重={grp['count']}×{single:.3f}×{kpm(d):.4f}={w:.2f}kg；{_anchor_note(concrete_grade, grp['grade'], d, settings, af)}")
    st = parse_stirrup(rb.get("stirrup"))
    if st:
        # 22G101-1 柱箍筋加密区 max(Hn/6, hc, 500)；无抗震等级时按公开构造口径估算并写入公式
        dense_each = max(settings.get("dense_zone_min_m", 0.5), H / 6.0, max(b, h))
        _, w, n, f = _stirrup_quantity(H, b, h, st, dense_each, cover, settings)
        total_w += w
        q["rebar_details"].append(_bar_line(w, f"箍筋 {st['grade']} d={st['diameter_mm']:g}@{st['spacing_dense_mm']:g}/{st['spacing_normal_mm']:g}", st["diameter_mm"], q["formulas"], st["grade"]))
        q["formulas"].append(f"柱箍筋加密区每端=max(0.5, Hn/6={H/6:.3f}, hc={max(b,h):.3f})={dense_each:.3f}m")
        q["formulas"].extend(f)
        q["stirrup_count"] = n
    # 节点区箍筋（如标注“节点区箍筋C12@100(3)”）：按节点核心区高 0.5m 估算
    jst = parse_stirrup(rb.get("joint_stirrup"))
    if jst:
        # 节点核心区按高 0.5m 估算，箍筋沿节点区全高按加密间距布置
        n_joint = math.floor(0.5 / max(jst["spacing_dense_mm"] / 1000.0, 1e-6) + 1e-9) + 1
        d = jst["diameter_mm"]
        hook = 2 * settings["stirrup_hook_factor"] * d / 1000.0
        inner_b = max(b - 2 * cover, 0.0); inner_h = max(h - 2 * cover, 0.0)
        legs = int(jst.get("legs", 2) or 2)
        jb, jh = jst.get("legs_b"), jst.get("legs_h")
        if jb and jh and (int(jb) > 2 or int(jh) > 2):
            extra = max(int(jb) - 2, 0) * inner_b + max(int(jh) - 2, 0) * inner_h
            legs_desc = f"{int(jb)}×{int(jh)}复合箍"
            extra_formula = f"+({int(jb)}-2)×{inner_b:.3f}+({int(jh)}-2)×{inner_h:.3f}"
        else:
            extra = max(legs - 2, 0) * max(inner_b, inner_h)
            legs_desc = f"{legs}肢箍"
            extra_formula = f"+({legs}-2)×max(内b,内h)={extra:.3f}" if legs > 2 else ""
        single = 2 * (inner_b + inner_h) + hook + extra
        w = n_joint * single * kpm(d)
        total_w += w
        q["rebar_details"].append(_bar_line(w, f"节点区箍筋 {jst['grade']} d={d:g}@{jst['spacing_dense_mm']:g}", d, q["formulas"], jst["grade"]))
        q["formulas"].append(f"柱节点区箍筋 {jst['grade']} d={d:g}@{jst['spacing_dense_mm']:g}（{legs_desc}）：节点区高按0.5m，根数=floor(0.5/{jst['spacing_dense_mm']/1000:.3f})+1={n_joint}根；"
                             f"单根=2×({inner_b:.3f}+{inner_h:.3f})+2×11.9d{extra_formula}={single:.3f}m；重={n_joint}×{single:.3f}×{kpm(d):.4f}={w:.2f}kg")
    # 柱拉筋（如“拉筋C6@400”）：沿柱高 @s，单根=短边内净尺寸+2×11.9d
    tie = civil_rules.parse_tie_spec(rb.get("tie"))
    if tie:
        d = tie["diameter_mm"]
        sp = max(tie["spacing_x_mm"] / 1000.0, 1e-6)
        n_tie = math.floor(H / sp + 1e-9) + 1
        hook = 2 * settings["stirrup_hook_factor"] * d / 1000.0
        inner_short = min(max(b - 2 * cover, 0.0), max(h - 2 * cover, 0.0))
        single = inner_short + hook
        w = n_tie * single * kpm(d)
        total_w += w
        q["rebar_details"].append(_bar_line(w, f"柱拉筋 {tie['grade']} d={d:g}@{tie['spacing_x_mm']:g}", d, q["formulas"], tie["grade"]))
        q["formulas"].append(f"柱拉筋 {tie['grade']} d={d:g}@{tie['spacing_x_mm']:g}：根数=floor({H:.2f}/{sp:.3f})+1={n_tie}根；"
                             f"单根=短边内净{inner_short:.3f}+2×11.9d={single:.3f}m；重={w:.2f}kg")
        q["tie_count"] = n_tie
    q["rebar_kg"] = total_w


def _rebar_beam(e, q, settings, cover, anchor_factor, kpm):
    rb = e.get("rebar") or {}
    g = e["geometry"]
    L = segment_length_2d(g)
    b, h = g["width"], g["height"]
    concrete_grade = e.get("concrete_grade", "") or "C30"
    total_w = 0.0
    for label, key in (("上部纵筋", "top"), ("下部纵筋", "bottom"), ("侧面筋", "side")):
        for grp in parse_main_bars(rb.get(key)):
            d = grp["diameter_mm"]
            af = anchor_factor(grp["grade"], d)
            single = L + 2 * af * d / 1000.0
            w = grp["count"] * single * kpm(d)
            total_w += w
            q["rebar_details"].append(_bar_line(w, f"{label} {grp['count']}{grp['symbol']}{d:g}", d, q["formulas"], grp["grade"]))
            q["formulas"].append(f"梁{label} {grp['count']}{grp['grade']} d={d:g}：单根 L+2×{af}d={single:.3f}m；"
                                 f"重={grp['count']}×{single:.3f}×{kpm(d):.4f}={w:.2f}kg；{_anchor_note(concrete_grade, grp['grade'], d, settings, af)}")
    st = parse_stirrup(rb.get("stirrup"))
    if st:
        dense_each = max(settings.get("dense_zone_min_m", 0.5), settings.get("dense_zone_height_factor", 1.5) * h)
        _, w, n, f = _stirrup_quantity(L, b, h, st, dense_each, cover, settings)
        total_w += w
        q["rebar_details"].append(_bar_line(w, f"箍筋 {st['grade']} d={st['diameter_mm']:g}@{st['spacing_dense_mm']:g}/{st['spacing_normal_mm']:g}", st["diameter_mm"], q["formulas"], st["grade"]))
        q["formulas"].extend(f)
        q["stirrup_count"] = n
    q["rebar_kg"] = total_w


def _slab_bar_dir(text: Optional[str], span: float, n_perp: float, settings: Dict[str, Any],
                  anchor_factor, kpm, label: str, q: List[Dict[str, Any]], formulas: List[str], layer: str,
                  concrete_grade: str = "C30") -> float:
    if not text:
        return 0.0
    st = parse_stirrup(text)
    if not st:
        return 0.0
    sp = max(st["spacing_normal_mm"] / 1000.0, 1e-6)
    n = math.floor(n_perp / sp + 1e-9) + 1
    d = st["diameter_mm"]
    af = anchor_factor(st["grade"], d)
    single = span + 2 * af * d / 1000.0
    w = n * single * kpm(d)
    q.append(_bar_line(w, f"{label} {st['grade']} d={d:g}@{st['spacing_normal_mm']:g}", d, formulas, st["grade"]))
    formulas.append(f"{label} {st['grade']} d={d:g}@{st['spacing_normal_mm']:g}：根数=floor({n_perp:.2f}/{sp:.3f})+1={n}根；"
                    f"单根={span:.2f}+2×{af}d={single:.3f}m；重={n}×{single:.3f}×{kpm(d):.4f}={w:.2f}kg")
    return w


def _slab_anchor_factor_factory(e, settings, anchor_factor):
    return anchor_factor


def _rebar_slab(e, q, settings, anchor_factor, kpm, default_bottom: Optional[str] = None, default_top: Optional[str] = None):
    rb = e.get("rebar") or {}
    g = e["geometry"]
    w, d = g["width"], g["depth"]
    concrete_grade = e.get("concrete_grade", "") or "C30"
    anchor_f = anchor_factor("HRB400", 25)
    total_w = 0.0
    bx = rb.get("bottom_x") or rb.get("bottom") or default_bottom
    by = rb.get("bottom_y") or rb.get("bottom") or default_bottom
    tx = rb.get("top_x") or rb.get("top") or default_top
    ty = rb.get("top_y") or rb.get("top") or default_top
    total_w += _slab_bar_dir(bx, w, d, settings, anchor_factor, kpm, "板底筋X向", q["rebar_details"], q["formulas"], "bottom", concrete_grade)
    total_w += _slab_bar_dir(by, d, w, settings, anchor_factor, kpm, "板底筋Y向", q["rebar_details"], q["formulas"], "bottom", concrete_grade)
    total_w += _slab_bar_dir(tx, w, d, settings, anchor_factor, kpm, "板面筋X向", q["rebar_details"], q["formulas"], "top", concrete_grade)
    total_w += _slab_bar_dir(ty, d, w, settings, anchor_factor, kpm, "板面筋Y向", q["rebar_details"], q["formulas"], "top", concrete_grade)
    q["rebar_kg"] = total_w


def _rebar_footing(e, q, settings, cover, kpm):
    rb = e.get("rebar") or {}
    g = e["geometry"]
    w, d = g["width"], g["depth"]
    bx = rb.get("bottom_x") or rb.get("bottom") or rb.get("main")
    by = rb.get("bottom_y") or rb.get("bottom") or rb.get("main")
    total_w = 0.0
    if bx:
        if isinstance(bx, str) and bx[:1].isdigit():
            bx = "C" + bx
        st = parse_stirrup(bx)
        if st:
            sp = max(st["spacing_normal_mm"] / 1000.0, 1e-6)
            n = math.floor(d / sp) + 1
            dmm = st["diameter_mm"]
            single = w - 2 * cover
            wt = n * single * kpm(dmm)
            total_w += wt
            q["rebar_details"].append(_bar_line(wt, f"基础底筋X向 d={dmm:g}@{st['spacing_normal_mm']:g}", dmm, q["formulas"], st["grade"]))
            q["formulas"].append(f"基础底筋X向：根数=floor({d}/{sp})+1={n}根，单根={w}-2×保护层={single:.3f}m，重={wt:.2f}kg")
    if by:
        st = parse_stirrup(by)
        if st:
            sp = max(st["spacing_normal_mm"] / 1000.0, 1e-6)
            n = math.floor(w / sp) + 1
            dmm = st["diameter_mm"]
            single = d - 2 * cover
            wt = n * single * kpm(dmm)
            total_w += wt
            q["rebar_details"].append(_bar_line(wt, f"基础底筋Y向 d={dmm:g}@{st['spacing_normal_mm']:g}", dmm, q["formulas"], st["grade"]))
            q["formulas"].append(f"基础底筋Y向：根数=floor({w}/{sp})+1={n}根，单根={d}-2×保护层={single:.3f}m，重={wt:.2f}kg")
    q["rebar_kg"] = total_w


def _rebar_wall(e, q, settings, cover, anchor_factor, kpm):
    rb = e.get("rebar") or {}
    g = e["geometry"]
    L = segment_length_2d(g)
    H = g.get("height", 3.6)
    t = g.get("thickness", 0.2)
    concrete_grade = e.get("concrete_grade", "") or "C30"
    total_w = 0.0
    for label, key, span, n_perp in (
        ("墙竖向分布筋", "vertical", H, L),
        ("墙水平分布筋", "horizontal", L, H),
    ):
        st = parse_stirrup(rb.get(key))
        if not st:
            continue
        sp = max(st["spacing_normal_mm"] / 1000.0, 1e-6)
        n = math.floor(n_perp / sp + 1e-9) + 1
        faces = int(rb.get("faces", 2))
        d = st["diameter_mm"]
        af = anchor_factor(st["grade"], d)
        single = span + 2 * af * d / 1000.0
        wt = n * faces * single * kpm(d)
        total_w += wt
        q["rebar_details"].append(_bar_line(wt, f"{label} {st['grade']} d={d:g}@{st['spacing_normal_mm']:g} 双面", d, q["formulas"], st["grade"]))
        q["formulas"].append(f"{label}：根数=(floor({n_perp:.2f}/{sp:.3f})+1)×{faces}面={n*faces}根；"
                             f"单根={span:.2f}+2×{af}d={single:.3f}m；重={wt:.2f}kg；{_anchor_note(concrete_grade, st['grade'], d, settings, af)}")
    # 墙拉筋（梅花/双向矩形）：根数≈墙净面积/(sx·sy)×布置系数；单根=墙厚-2×保护层+2×11.9d
    tie = civil_rules.parse_tie_spec(rb.get("tie"))
    if tie:
        sx = max(tie["spacing_x_mm"] / 1000.0, 1e-6)
        sy = max(tie["spacing_y_mm"] / 1000.0, 1e-6)
        area = float(q.get("area_m2") or (L * H))
        lf = float(tie.get("layout_factor", 1.0) or 1.0)
        n_tie = int(math.ceil(area / (sx * sy) * lf - 1e-9)) if area > 0 else 0
        d = tie["diameter_mm"]
        hook = 2 * settings["stirrup_hook_factor"] * d / 1000.0
        single = max(t - 2 * cover, 0.0) + hook
        wt = n_tie * single * kpm(d)
        total_w += wt
        q["rebar_details"].append(_bar_line(wt, f"墙拉筋 {tie['grade']} d={d:g}@{tie['spacing_x_mm']:g}×{tie['spacing_y_mm']:g} {tie['layout']}", d, q["formulas"], tie["grade"]))
        q["formulas"].append(f"墙拉筋 {tie['grade']} d={d:g}@{tie['spacing_x_mm']:g}×{tie['spacing_y_mm']:g}（{tie['layout']}，系数{lf:g}）："
                             f"根数=ceil(墙净面积{area:.3f}/({sx:.3f}×{sy:.3f})×{lf:g})={n_tie}根；"
                             f"单根=墙厚{t:.3f}-2×保护层{cover:.3f}+2×11.9d={single:.3f}m；重={wt:.2f}kg")
        q["tie_count"] = n_tie
    q["rebar_kg"] = total_w


def compute_quantities(model: Dict[str, Any]) -> Dict[str, Any]:
    """对整个规范化模型计算工程量，返回 {meta, by_element, summary, items}。"""
    settings = model.get("settings") or {}
    elements = model.get("elements") or []
    storeys = {s["id"]: s for s in model.get("storeys") or []}
    # 洞口按宿主墙/板归集
    openings_by_host: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in elements:
        if e["kind"] in {"door", "window"}:
            host = e["geometry"].get("host_id") or e.get("host_id")
            if host:
                openings_by_host[host].append(e)
        # 楼板预留洞（可选）
        for op in e["geometry"].get("openings", []) or []:
            openings_by_host[e["id"]].append({"geometry": op})
    by_el: Dict[str, Dict[str, Any]] = {}
    for e in elements:
        q = quantities_for_element(e, settings, openings_by_host)
        q["unit"] = _primary_unit(e)
        by_el[e["id"]] = q
    # 汇总
    def agg(iters):
        keys = ["concrete_m3", "formwork_m2", "rebar_kg", "masonry_m3", "length_m", "area_m2",
                "surface_m2", "weight_kg", "count", "wire_length_m"]
        out = {k: 0.0 for k in keys}
        for q in iters:
            for k in keys:
                out[k] += float(q.get(k, 0.0) or 0.0)
        out["steel_mass_kg"] = out["rebar_kg"] + out["weight_kg"]
        return {k: round(v, 3) for k, v in out.items()}

    totals = agg(by_el.values())
    by_storey = {}
    for sid in storeys:
        by_storey[sid] = agg(by_el[e["id"]] for e in elements if e["storey"] == sid)
    by_category: Dict[str, Any] = {}
    for cat in sorted({e["category"] for e in elements}):
        by_category[cat] = agg(by_el[e["id"]] for e in elements if e["category"] == cat)
        by_category[cat]["count_elements"] = sum(1 for e in elements if e["category"] == cat)
    by_discipline: Dict[str, Any] = {}
    for disc in sorted({e["discipline"] for e in elements}):
        by_discipline[disc] = agg(by_el[e["id"]] for e in elements if e["discipline"] == disc)
        by_discipline[disc]["count_elements"] = sum(1 for e in elements if e["discipline"] == disc)
    # v2.7：安装管道按 管材种类 / 连接方式 汇总（便于与 GQI 构件做法核对）
    mep_by_type: Dict[str, Any] = {}
    mep_by_connection: Dict[str, Any] = {}
    for e in elements:
        if e["kind"] != "pipe":
            continue
        q = by_el[e["id"]]
        ptype = e.get("pipe_type") or e.get("material_cn") or e.get("material") or "未分类"
        conn = e.get("connection") or "未判定"
        for bucket, key in ((mep_by_type, ptype), (mep_by_connection, conn)):
            b = bucket.setdefault(key, {"count": 0, "length_m": 0.0, "surface_m2": 0.0,
                                        "weight_kg": 0.0, "riser_count": 0, "riser_length_m": 0.0})
            b["count"] += 1
            b["length_m"] += float(q.get("length_m", 0.0) or 0.0)
            b["surface_m2"] += float(q.get("surface_m2", 0.0) or 0.0)
            b["weight_kg"] += float(q.get("weight_kg", 0.0) or 0.0)
            if mep_rules.is_riser(e):
                b["riser_count"] += 1
                b["riser_length_m"] += float(q.get("length_m", 0.0) or 0.0)
    for bucket in (mep_by_type, mep_by_connection):
        for b in bucket.values():
            for k in ("length_m", "surface_m2", "weight_kg", "riser_length_m"):
                b[k] = round(b[k], 3)
    # v2.8：混凝土按强度等级/抗渗/种类汇总；钢筋按牌号与钢筋角色（纵筋/箍筋/拉筋/分布筋）汇总
    concrete_by_grade: Dict[str, Any] = {}
    for e in elements:
        grade = e.get("concrete_grade") or ""
        q = by_el[e["id"]]
        if not grade or float(q.get("concrete_m3", 0.0) or 0.0) <= 0:
            continue
        dur = str(e.get("concrete_durability") or "").strip()
        gkey = f"{grade} {dur}".strip()  # 同强度等级按抗渗/抗冻分列，避免 C35 与 C35 P8 混算
        b = concrete_by_grade.setdefault(gkey, {
            "grade": grade, "durability": dur, "concrete_m3": 0.0, "formwork_m2": 0.0, "count_elements": 0,
            "durabilities": set(), "concrete_types": set(), "mixes": set(), "categories": set(),
        })
        b["concrete_m3"] += float(q.get("concrete_m3", 0.0) or 0.0)
        b["formwork_m2"] += float(q.get("formwork_m2", 0.0) or 0.0)
        b["count_elements"] += 1
        if dur: b["durabilities"].add(dur)
        if e.get("concrete_type"): b["concrete_types"].add(e["concrete_type"])
        if e.get("concrete_mix"): b["mixes"].add(e["concrete_mix"])
        if e.get("category"): b["categories"].add(e["category"])
    for b in concrete_by_grade.values():
        b["concrete_m3"] = round(b["concrete_m3"], 3)
        b["formwork_m2"] = round(b["formwork_m2"], 3)
        b["durabilities"] = sorted(b["durabilities"])
        b["concrete_types"] = sorted(b["concrete_types"])
        b["mixes"] = sorted(b["mixes"])
        b["categories"] = sorted(b["categories"])

    rebar_by_grade: Dict[str, Any] = {}
    rebar_by_role: Dict[str, Any] = {}

    def _role_of(item: str) -> str:
        if "拉筋" in item:
            return "拉筋"
        if "箍筋" in item:
            return "箍筋"
        if "分布筋" in item:
            return "分布筋"
        if "节点区" in item:
            return "节点区箍筋"
        return "纵筋/主筋"

    for e in elements:
        q = by_el[e["id"]]
        for d in q.get("rebar_details") or []:
            grade = d.get("steel_grade") or "未注明"
            w = float(d.get("weight_kg", 0.0) or 0.0)
            role = _role_of(str(d.get("item", "")))
            gb = rebar_by_grade.setdefault(grade, {"grade": grade, "weight_kg": 0.0, "items": 0, "by_role": {}})
            gb["weight_kg"] += w
            gb["items"] += 1
            gb["by_role"][role] = round(gb["by_role"].get(role, 0.0) + w, 3)
            rb = rebar_by_role.setdefault(role, {"role": role, "weight_kg": 0.0, "items": 0})
            rb["weight_kg"] += w
            rb["items"] += 1
    for gb in rebar_by_grade.values():
        gb["weight_kg"] = round(gb["weight_kg"], 3)
    for rb in rebar_by_role.values():
        rb["weight_kg"] = round(rb["weight_kg"], 3)

    civil_summary = {
        "concrete_grades": sorted({b["grade"] for b in concrete_by_grade.values()}),
        "rebar_grades": sorted(k for k in rebar_by_grade.keys() if k != "未注明"),
        "column_count": sum(1 for e in elements if e.get("kind") == "column"),
        "shear_wall_count": sum(1 for e in elements if e.get("kind") == "wall" and e.get("category") == "剪力墙"),
        "columns_with_layout_rebar": sum(1 for e in elements if e.get("kind") == "column" and (e.get("rebar") or {}).get("main_detail")),
        "columns_with_tie": sum(1 for e in elements if e.get("kind") == "column" and (e.get("rebar") or {}).get("tie")),
        "walls_with_tie": sum(1 for e in elements if e.get("kind") == "wall" and (e.get("rebar") or {}).get("tie")),
        "edge_members": sum(1 for e in elements if e.get("wall_member_type")),
        "code_basis": civil_rules.CODE_BASIS,
    }
    return {
        "meta": {
            "tool": "cad-building-modeler/quantities",
            "version": "2.8.0",
            "basis": settings.get("quota_basis", "江西省2024清单计价规范、江西省2017定额"),
            "region": settings.get("region", "江西"),
            "settings": settings,
            "civil_rules_version": civil_rules.RULES_VERSION,
            "civil_code_basis": civil_rules.CODE_BASIS,
            "note": "参数化估算口径；所有公式见 by_element[id].formulas；结算以广联达内置规则与地方定额为准。",
        },
        "by_element": by_el,
        "summary": {
            "totals": totals,
            "by_storey": by_storey,
            "by_category": by_category,
            "by_discipline": by_discipline,
            "mep_by_pipe_type": mep_by_type,
            "mep_by_connection": mep_by_connection,
            "concrete_by_grade": concrete_by_grade,
            "rebar_by_grade": rebar_by_grade,
            "rebar_by_role": rebar_by_role,
            "civil_summary": civil_summary,
        },
    }


def _primary_unit(e: Dict[str, Any]) -> str:
    k = e["kind"]
    if k in {"column", "beam", "slab", "footing", "pile_cap", "pile", "stair"}:
        return "m³"
    if k == "wall":
        return "m³" if e["category"] == "砌体墙" else "m³"
    if k in {"pipe", "duct", "cable_tray", "conduit"}:
        return "m"
    if k == "door":
        return "樘"
    if k == "window":
        return "樘"
    if k in {"equipment", "valve"}:
        return "台/个"
    return "项"