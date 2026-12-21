#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
model_schema.py — 建筑算量模型的数据结构、构件分类与广联达映射（v2.8.0）

模型中间文件 model.json 是 CAD 识别与三维导出/算量之间的唯一真值：
  meta / settings / storeys / grids / elements

坐标单位：米；角度：度；标高：米（相对 ±0.000）。
构件几何约定：
  - 点式（column/footing/equipment）：x, y, z（底面中心），width(X), depth(Y), height(Z)
  - 线式（beam/wall/foundation_beam/pipe/duct/cable_tray/conduit）：
        x1,y1,z1,x2,y2,z2；width/height 或 diameter（mm）
  - 面式（slab/stair）：x, y, z（左下角底面），width(X), depth(Y), thickness
  - 洞口/门窗（door/window）：x, y, z（底边中心），width, height, angle_deg
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

import mep_rules

VERSION = "2.8.0"

# 构件大类（kind）→ 中文名
KIND_CN: Dict[str, str] = {
    "footing": "基础",
    "pile": "桩",
    "pile_cap": "承台",
    "column": "柱",
    "beam": "梁",
    "slab": "板",
    "wall": "墙",
    "door": "门",
    "window": "窗",
    "stair": "楼梯",
    "pipe": "管道",
    "duct": "风管",
    "cable_tray": "桥架",
    "conduit": "配管",
    "equipment": "设备",
    "valve": "阀门/附件",
}

# 结构类型（category）→ 广联达 GTJ 构件类型 / GQI 构件类型
CATEGORY_MAP: Dict[str, Dict[str, Any]] = {
    # 土建
    "独立基础": {"kind": "footing", "discipline": "structure", "gtj": "独立基础"},
    "条形基础": {"kind": "footing", "discipline": "structure", "gtj": "条形基础"},
    "筏板基础": {"kind": "footing", "discipline": "structure", "gtj": "筏板基础"},
    "桩": {"kind": "pile", "discipline": "structure", "gtj": "桩"},
    "承台": {"kind": "pile_cap", "discipline": "structure", "gtj": "承台"},
    "基础梁": {"kind": "beam", "discipline": "structure", "gtj": "基础梁"},
    "框架柱": {"kind": "column", "discipline": "structure", "gtj": "框架柱"},
    "构造柱": {"kind": "column", "discipline": "structure", "gtj": "构造柱"},
    "暗柱": {"kind": "column", "discipline": "structure", "gtj": "暗柱"},
    "端柱": {"kind": "column", "discipline": "structure", "gtj": "端柱"},
    "框架梁": {"kind": "beam", "discipline": "structure", "gtj": "框架梁"},
    "屋面框架梁": {"kind": "beam", "discipline": "structure", "gtj": "屋面框架梁"},
    "非框架梁": {"kind": "beam", "discipline": "structure", "gtj": "非框架梁"},
    "连梁": {"kind": "beam", "discipline": "structure", "gtj": "连梁"},
    "圈梁": {"kind": "beam", "discipline": "structure", "gtj": "圈梁"},
    "过梁": {"kind": "beam", "discipline": "structure", "gtj": "过梁"},
    "现浇板": {"kind": "slab", "discipline": "structure", "gtj": "现浇板"},
    "悬挑板": {"kind": "slab", "discipline": "structure", "gtj": "现浇板"},
    "楼梯": {"kind": "stair", "discipline": "structure", "gtj": "楼梯"},
    "剪力墙": {"kind": "wall", "discipline": "structure", "gtj": "剪力墙"},
    "砌体墙": {"kind": "wall", "discipline": "architecture", "gtj": "砌体墙"},
    "门": {"kind": "door", "discipline": "architecture", "gtj": "门"},
    "窗": {"kind": "window", "discipline": "architecture", "gtj": "窗"},
    # 安装（GQI）
    "给水管道": {"kind": "pipe", "discipline": "mep", "system": "给水", "gqi": "给水管"},
    "排水管道": {"kind": "pipe", "discipline": "mep", "system": "排水", "gqi": "排水管"},
    "消防管道": {"kind": "pipe", "discipline": "mep", "system": "消防", "gqi": "消防管"},
    "空调水管道": {"kind": "pipe", "discipline": "mep", "system": "空调水", "gqi": "空调水管"},
    "热水管道": {"kind": "pipe", "discipline": "mep", "system": "热水", "gqi": "给水管"},
    "中水管道": {"kind": "pipe", "discipline": "mep", "system": "中水", "gqi": "给水管"},
    "采暖管道": {"kind": "pipe", "discipline": "mep", "system": "采暖", "gqi": "空调水管"},
    "空调风管": {"kind": "duct", "discipline": "mep", "system": "空调风", "gqi": "风管"},
    "防排烟风管": {"kind": "duct", "discipline": "mep", "system": "防排烟", "gqi": "风管"},
    "通风风管": {"kind": "duct", "discipline": "mep", "system": "通风", "gqi": "风管"},
    "电缆桥架": {"kind": "cable_tray", "discipline": "mep", "system": "强电", "gqi": "桥架"},
    "电气配管": {"kind": "conduit", "discipline": "mep", "system": "强电", "gqi": "配管"},
    "给水设备": {"kind": "equipment", "discipline": "mep", "system": "给水", "gqi": "设备"},
    "消防设备": {"kind": "equipment", "discipline": "mep", "system": "消防", "gqi": "设备"},
    "配电箱": {"kind": "equipment", "discipline": "mep", "system": "强电", "gqi": "配电箱"},
    "弱电设备": {"kind": "equipment", "discipline": "mep", "system": "弱电", "gqi": "设备"},
    "消防电设备": {"kind": "equipment", "discipline": "mep", "system": "火灾报警", "gqi": "设备"},
    "暖通设备": {"kind": "equipment", "discipline": "mep", "system": "空调", "gqi": "设备"},
    "阀门": {"kind": "valve", "discipline": "mep", "system": "给水", "gqi": "阀门"},
    "其他": {"kind": "equipment", "discipline": "mep", "gqi": "其他"},
}

# 材质默认强度/密度
CONCRETE_GRADES = {"C15", "C20", "C25", "C30", "C35", "C40", "C45", "C50", "C55", "C60", "C65", "C70", "C75", "C80"}
MATERIAL_DENSITY = {
    "concrete": 2500.0,       # kg/m3
    "reinforced_concrete": 2500.0,
    "masonry": 1800.0,
    "steel": 7850.0,
    "rebar": 7850.0,
}
DEFAULT_SETTINGS: Dict[str, Any] = {
    "units": "m",
    "concrete_cover_mm": 25,
    "stirrup_hook_factor": 11.9,     # 箍筋弯钩增加长度 = 11.9d
    "bar_anchor_factor": 35,         # 兼容旧口径：bar_anchor_mode=fixed 时使用的固定锚固系数
    "bar_anchor_mode": "code_table",  # v2.8：默认按 22G101-1 混凝土等级/钢筋牌号/抗震等级查表
    "seismic_level": "",              # 抗震等级：特一级/一级/二级/三级/四级（空=非抗震 lab）
    "civil_rules_version": "2.8.0",
    "rebar_kg_per_m_factor": 0.00617,  # d^2 × 0.00617 kg/m
    "dense_zone_min_m": 0.5,
    "dense_zone_height_factor": 1.5,  # 梁端加密区 ≥ 1.5hb
    "steel_pipe_thickness_mm": 3.0,
    "region": "江西",
    "quota_basis": "江西省2024清单计价规范、江西省2017定额",
    "stairs_rise_m": 0.15,
    "stairs_tread_m": 0.28,
}

GUID_RE = re.compile(r"^[A-Za-z0-9_]{1,80}$")


class ModelValidationError(ValueError):
    pass


def kind_of(category: str) -> str:
    if category in CATEGORY_MAP:
        return CATEGORY_MAP[category]["kind"]
    raise ModelValidationError(f"未知构件类型 category={category!r}，允许值：{', '.join(CATEGORY_MAP)}")


def discipline_of(category: str) -> str:
    return CATEGORY_MAP[category]["discipline"]


def normalize_element(raw: Dict[str, Any], storeys: List[str], settings: Dict[str, Any]) -> Dict[str, Any]:
    """补齐默认字段并做基础校验，不修改入参。"""
    e = dict(raw)
    if not e.get("category"):
        raise ModelValidationError(f"构件 {e.get('id', '?')} 缺少 category（结构类型）")
    cat = e["category"]
    meta = CATEGORY_MAP.get(cat)
    if not meta:
        raise ModelValidationError(f"构件 {e.get('id', '?')} 的 category={cat!r} 不受支持；请使用 model_schema.CATEGORY_MAP 中的类型")
    e["kind"] = meta["kind"]
    e["discipline"] = e.get("discipline") or meta["discipline"]
    if e["discipline"] == "mep":
        e["system"] = e.get("system") or meta.get("system") or "其他"
    if not e.get("id"):
        raise ModelValidationError("构件缺少 id")
    if not e.get("storey"):
        raise ModelValidationError(f"构件 {e['id']} 缺少 storey")
    if e["storey"] not in storeys:
        raise ModelValidationError(f"构件 {e['id']} 的楼层 {e['storey']!r} 不在 storeys 中")
    e.setdefault("name", e["id"])
    if not e.get("material"):
        if e["discipline"] != "mep":
            e["material"] = "masonry" if cat == "砌体墙" else ("reinforced_concrete" if e["kind"] not in {"door", "window"} else "steel")
        elif e["kind"] == "pipe":
            e["material"] = ""
        elif e["kind"] == "conduit":
            e["material"] = "pc"
        elif e["kind"] == "duct":
            e["material"] = "galvanized_steel"
        else:
            e["material"] = "steel"
    if e["material"] == "reinforced_concrete" or e["material"] == "concrete":
        e.setdefault("concrete_grade", "C30")
        e.setdefault("concrete_durability", "")
        e.setdefault("concrete_type", "现浇混凝土")
        e.setdefault("concrete_mix", "")
        e.setdefault("concrete_grade_source", "model_schema 默认 C30（需复核）")
        e.setdefault("concrete_cover_mm", int(settings.get("concrete_cover_mm", 25)))
    e.setdefault("rebar", {})
    e.setdefault("source", {})
    e.setdefault("confidence", 1.0)
    e.setdefault("tags", [])
    # 默认几何值
    g = dict(e.get("geometry") or {})
    if e["kind"] in {"column", "footing", "equipment", "pile_cap", "pile"}:
        g.setdefault("x", 0.0); g.setdefault("y", 0.0); g.setdefault("z", 0.0)
        g.setdefault("width", 0.5); g.setdefault("depth", g.get("width", 0.5)); g.setdefault("height", 3.6)
        if e["kind"] == "pile":
            g.setdefault("diameter", g.get("width", 0.5)); g.setdefault("height", 6.0)
    elif e["kind"] in {"beam", "wall", "pipe", "duct", "cable_tray", "conduit"}:
        for k in ("x1", "y1", "x2", "y2"):
            if k not in g:
                raise ModelValidationError(f"构件 {e['id']} 几何缺少 {k}")
        g.setdefault("z1", 0.0); g.setdefault("z2", g.get("z1", 0.0))
        if e["kind"] == "beam":
            g.setdefault("width", 0.3); g.setdefault("height", 0.6)
        elif e["kind"] == "wall":
            g.setdefault("thickness", 0.2); g.setdefault("height", 3.6)
            g.setdefault("bottom_z", 0.0)
        elif e["kind"] == "pipe":
            g.setdefault("diameter_mm", 100.0)
            if not g.get("diameter_label"):
                g["diameter_label"] = f"DN{float(g['diameter_mm']):g}"
            attrs = mep_rules.resolve_pipe_attributes(e.get("system", ""), e.get("subsystem", ""), g["diameter_label"])
            if attrs:
                if not e.get("material"):
                    e["material"] = attrs["material"]
                e.setdefault("pipe_type", attrs["pipe_type"])
                e.setdefault("pipe_type_key", attrs["pipe_type_key"])
                e.setdefault("material_cn", attrs["material_cn"])
                e.setdefault("material_group", attrs["material_group"])
                e.setdefault("connection", attrs["connection"])
                e.setdefault("connection_basis", attrs["connection_basis"])
                g.setdefault("dn_mm", attrs["dn_mm"])
                g.setdefault("outer_diameter_mm", attrs["outer_diameter_mm"])
                g.setdefault("wall_thickness_mm", attrs["wall_thickness_mm"])
        elif e["kind"] == "duct":
            g.setdefault("width_mm", 800.0); g.setdefault("height_mm", 400.0)
        elif e["kind"] == "cable_tray":
            g.setdefault("width_mm", 300.0); g.setdefault("height_mm", 100.0)
        elif e["kind"] == "conduit":
            g.setdefault("diameter_mm", 20.0)
            if not g.get("diameter_label"):
                g["diameter_label"] = f"PC{float(g['diameter_mm']):g}"
            cattrs = mep_rules.parse_conduit_attributes(g["diameter_label"], e.get("name", ""))
            if cattrs:
                if not e.get("material") or e.get("material") == "pvc":
                    e["material"] = cattrs["material"]
                e.setdefault("conduit_type", cattrs["conduit_type"])
                e.setdefault("material_cn", cattrs["material_cn"])
                e.setdefault("material_group", cattrs["material_group"])
                e.setdefault("connection", cattrs["connection"])
                g.setdefault("wires", cattrs["wires"])
                g.setdefault("outer_diameter_mm", cattrs["outer_diameter_mm"])
    elif e["kind"] in {"slab", "stair"}:
        for k in ("x", "y", "width", "depth"):
            if k not in g:
                raise ModelValidationError(f"构件 {e['id']} 几何缺少 {k}")
        g.setdefault("z", 0.0)
        g.setdefault("thickness", 0.12 if e["kind"] == "slab" else 0.15)
    elif e["kind"] in {"door", "window", "valve"}:
        g.setdefault("x", 0.0); g.setdefault("y", 0.0); g.setdefault("z", 0.0)
        if e["kind"] == "door":
            g.setdefault("width", 1.0); g.setdefault("height", 2.1)
        elif e["kind"] == "window":
            g.setdefault("width", 1.5); g.setdefault("height", 1.8); g.setdefault("sill_height", 0.9)
        else:
            g.setdefault("width", 0.3); g.setdefault("depth", 0.3); g.setdefault("height", 0.3)
        g.setdefault("angle_deg", 0.0)
    else:
        raise ModelValidationError(f"构件 {e['id']} kind={e['kind']} 不支持")
    e["geometry"] = g
    return e


def validate_model(model: Dict[str, Any]) -> Dict[str, Any]:
    """校验并返回规范化后的副本（不修改入参）。"""
    m = dict(model)
    storeys = m.get("storeys") or []
    if not storeys:
        raise ModelValidationError("模型缺少 storeys（至少一层）")
    storey_ids: List[str] = []
    for s in storeys:
        if not s.get("id") or not s.get("name"):
            raise ModelValidationError("storey 必须有 id 和 name")
        if s["id"] in storey_ids:
            raise ModelValidationError(f"楼层 id 重复：{s['id']}")
        s.setdefault("elevation", 0.0)
        s.setdefault("height", 3.6)
        storey_ids.append(s["id"])
    m["storeys"] = storeys
    settings = dict(DEFAULT_SETTINGS)
    settings.update(m.get("settings") or {})
    m["settings"] = settings
    elements = m.get("elements") or []
    if not elements:
        raise ModelValidationError("模型缺少 elements（至少一个构件）")
    ids = set()
    normalized: List[Dict[str, Any]] = []
    for raw in elements:
        e = normalize_element(raw, storey_ids, settings)
        if e["id"] in ids:
            raise ModelValidationError(f"构件 id 重复：{e['id']}")
        ids.add(e["id"])
        normalized.append(e)
    # 跨层立管服务楼层（按模型楼层标高区间自动计算）
    for e in normalized:
        if e["kind"] in {"pipe", "conduit"} and mep_rules.is_riser(e) and not e.get("spans_storeys"):
            g = e["geometry"]
            e["spans_storeys"] = mep_rules.covered_storeys_for(
                (float(g.get("z1", 0.0)), float(g.get("z2", 0.0))), m["storeys"])
            e.setdefault("is_riser", True)
    # 洞口宿主检查
    for e in normalized:
        host = e["geometry"].get("host_id") or e.get("host_id")
        if host and host not in ids:
            raise ModelValidationError(f"构件 {e['id']} 的 host_id={host!r} 不存在")
    m["elements"] = normalized
    return m


def segment_length_3d(g: Dict[str, Any]) -> float:
    return math.dist((g["x1"], g["y1"], g.get("z1", 0.0)), (g["x2"], g["y2"], g.get("z2", g.get("z1", 0.0))))


def segment_length_2d(g: Dict[str, Any]) -> float:
    return math.hypot(g["x2"] - g["x1"], g["y2"] - g["y1"])


def storey_height(storey: Dict[str, Any]) -> float:
    return float(storey.get("height") or 3.6)


def storey_elevation(storey: Dict[str, Any]) -> float:
    return float(storey.get("elevation") or 0.0)


def grid_label_to_xy(grid: Dict[str, Any], label: str) -> Optional[Tuple[float, float]]:
    """grid 可以是 {'A1':[x,y]} 字典，或 {'x':{'A':x,...},'y':{'1':y,...}}。"""
    if not grid or not label:
        return None
    if label in grid and isinstance(grid[label], (list, tuple)) and len(grid[label]) >= 2:
        return float(grid[label][0]), float(grid[label][1])
    if "x" in grid and "y" in grid:
        m = re.match(r"^([A-Za-z]+)(\d+)$", label)
        if m:
            ax, ay = m.group(1).upper(), m.group(2)
            if ax in grid["x"] and ay in grid["y"]:
                return float(grid["x"][ax]), float(grid["y"][ay])
    return None