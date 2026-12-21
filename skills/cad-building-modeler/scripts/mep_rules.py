#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mep_rules.py — 安装专业（给排水/消防/空调水/采暖/中水）识别规则单一真源（v2.8.0）

依据公开资料整理（均可在插件文档/报告中溯源）：
  1. 管径标注：GB/T 50106-2010《建筑给水排水制图标准》：
     - 水煤气输送钢管、镀锌钢管、铸铁管：公称直径 DN；
     - 无缝钢管、焊接钢管、铜管、不锈钢管：外径×壁厚（D×t / Φ×t）；
     - 塑料管（PP-R、PE、PVC-U 等）：公称外径 De / dn。
  2. 常用 DN—塑料外径对照：DN15→De20、DN20→De25、DN25→De32、DN32→De40、DN40→De50、
     DN50→De63、DN65→De75、DN80→De90、DN100→De110、DN125→De140、DN150→De160；
     排水 PVC-U 的 DN50/75/110/160 与公称外径同值（De50/De75/De110/De160）。
  3. 管材与连接方式：CJJ/T 154-2020《建筑给水金属管道工程技术标准》、GB 50015-2019、
     19S406《建筑排水管道安装-塑料管道》及广联达 GQI「设计说明信息」默认规则表：
     - 给水：给水用 PP-R 热熔；镀锌钢管 ≤DN100 螺纹、>DN100 沟槽；焊接钢管 ≤DN32 螺纹、>DN32 焊接；
       薄壁不锈钢管 ≤DN100 卡压、>DN100 沟槽/法兰；无缝钢管焊接；铜管焊接；
     - 排水：排水用 PVC-U 胶粘（承插粘接）；HDPE 热熔/电熔；排水铸铁管承插；
       雨水：镀锌钢管/铸铁管，本项目按图层/标注自动判定；
     - 消防：镀锌钢管（≤DN100 螺纹、>DN100 沟槽）；
     - 空调水/采暖：焊接钢管（≤DN32 螺纹、>DN32 焊接）或无缝钢管焊接。
  4. 电气配管：PC（硬质塑料管）、SC（焊接钢管）、JDG/KBG（紧定/扣压式薄壁钢导管）、
     FPC（半硬质塑料管）、MT/EMT（薄壁金属导管）。
  5. 立管：平面图用“系统编号 + 圆圈”表示（如 JL-1）；系统图用竖向线 + 编号/管径/起终标高表示。
     GQI 的「水系统图」正是从系统图提取立管（系统编号/构件名称/管道规格/起点标高/终点标高/系统类型），
     再在平面图按“系统编号 + 代表立管的圆”智能布置或手动布置立管。

本模块只做纯规则判定，不依赖 ezdxf / ifcopenshell，可被提取、导出、算量、自检共用。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 1) 管径解析
# ---------------------------------------------------------------------------

# DN → 钢管/铸铁管外径（mm，常用焊接/镀锌钢管系列，GB/T 3091 / GB/T 8163 常用值）
DN_TO_OUTER_STEEL: Dict[float, float] = {
    15: 21.3, 20: 26.9, 25: 33.7, 32: 42.4, 40: 48.3, 50: 60.3, 65: 76.1,
    80: 88.9, 100: 114.3, 125: 139.7, 150: 168.3, 200: 219.1, 250: 273.0, 300: 323.9,
}
# DN → PP-R/PE 等塑料给水管公称外径（mm）
DN_TO_OUTER_PLASTIC: Dict[float, float] = {
    15: 20, 20: 25, 25: 32, 32: 40, 40: 50, 50: 63, 65: 75,
    80: 90, 100: 110, 125: 140, 150: 160, 200: 200, 250: 250, 300: 315,
}
# DN → 常用壁厚（mm，仅用于无壁厚标注时的估算，不替代设计壁厚）
DN_DEFAULT_WALL_STEEL: Dict[float, float] = {
    15: 2.8, 20: 2.8, 25: 3.2, 32: 3.5, 40: 3.5, 50: 3.8, 65: 4.0, 80: 4.0,
    100: 4.5, 125: 4.5, 150: 5.0, 200: 6.0, 250: 7.0, 300: 8.0,
}
# 外径 → 公称直径（用于 De/Φ 标注反查 DN）
_OUTER_TO_DN: Dict[float, float] = {}
for _dn, _od in list(DN_TO_OUTER_PLASTIC.items()) + list(DN_TO_OUTER_STEEL.items()):
    _OUTER_TO_DN.setdefault(float(_od), float(_dn))
# 排水 PVC-U：DN 与公称外径同值
for _dn in (50, 75, 110, 125, 160, 200, 250, 315):
    _OUTER_TO_DN.setdefault(float(_dn), float(_dn))
_PLASTIC_OUTER_TO_DN: Dict[float, float] = {float(od): float(dn) for dn, od in DN_TO_OUTER_PLASTIC.items()}

CONDUIT_PREFIXES = ("JDG", "KBG", "FPC", "EMT", "PVC", "PC", "SC", "MT", "RC", "CP")
PIPE_DIAMETER_PREFIXES = ("DN", "DE", "DN", "D", "Φ")
_DIAMETER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z])(?P<prefix>JDG|KBG|FPC|EMT|PVC|PC|SC|MT|RC|CP|DN|De|dn|D|d|Φ|φ)\s*"
    r"(?P<num>\d+(?:\.\d+)?)(?:\s*×\s*(?P<wall>\d+(?:\.\d+)?))?",
    re.I,
)

_MATERIAL_HINTS: List[Tuple[str, Tuple[str, ...]]] = [
    ("galvanized_steel", ("热镀锌钢管", "镀锌钢管", "热镀锌", "镀锌")),
    ("seamless_steel", ("无缝钢管", "无缝钢", "无缝")),
    ("welded_steel", ("焊接钢管", "焊接钢", "焊管")),
    ("stainless_steel", ("薄壁不锈钢管", "不锈钢管", "不锈钢")),
    ("psp", ("钢塑复合管", "钢塑管", "钢塑")),
    ("copper", ("紫铜管", "黄铜管", "铜管")),
    ("cast_iron", ("排水铸铁管", "柔性铸铁管", "铸铁排水管", "球墨铸铁管", "铸铁管", "铸铁")),
    ("hdpe", ("HDPE", "高密度聚乙烯")),
    ("ppr", ("PP-R", "PPR", "无规共聚聚丙烯")),
    ("pe_rt", ("PE-RT", "PERT")),
    ("pe_x", ("PE-X", "PEX")),
    ("pb", ("PB管",)),
    ("pex_al", ("铝塑复合管", "铝塑管", "铝塑")),
    ("pvc_u", ("PVC-U", "UPVC", "U-PVC", "硬聚氯乙烯", "PVCU")),
]
_CONNECTION_HINTS: List[Tuple[str, Tuple[str, ...]]] = [
    ("沟槽连接", ("沟槽连接", "沟槽", "卡箍连接", "卡箍")),
    ("卡压式连接", ("卡压式连接", "卡压连接", "卡压", "环压连接", "环压")),
    ("电熔连接", ("电熔连接", "电熔")),
    ("热熔连接", ("热熔连接", "热熔")),
    ("胶粘连接", ("胶粘连接", "胶粘", "粘接连接", "承插粘接", "粘接", "粘结")),
    ("承插连接", ("承插连接", "承插")),
    ("螺纹连接", ("螺纹连接", "螺纹", "丝接", "丝扣")),
    ("法兰连接", ("法兰连接", "法兰")),
    ("焊接连接", ("焊接连接", "焊接", "焊接口")),
]

# 管材类型目录
PIPE_TYPES: Dict[str, Dict[str, Any]] = {
    "ppr": {"name": "给水用PP-R", "group": "plastic", "default_connection": "热熔连接",
            "basis": "GQI 设计说明默认：给水系统-给水用PP-R-全部管径-热熔连接；De≤110 热熔"},
    "pvc_u": {"name": "排水用PVC-U", "group": "plastic", "default_connection": "胶粘连接",
              "basis": "GQI 设计说明默认：排水/废水/污水系统-排水用PVC-U-全部管径-胶粘连接（承插粘接）"},
    "hdpe": {"name": "HDPE排水管", "group": "plastic", "default_connection": "热熔连接",
             "basis": "19S406 建筑排水塑料管道：HDPE 实壁管热熔/电熔连接"},
    "cast_iron": {"name": "排水铸铁管", "group": "cast_iron", "default_connection": "承插连接",
                  "basis": "GQI 设计说明默认：排水/雨水系统-铸铁排水管-全部管径-承插连接"},
    "galvanized_steel": {"name": "镀锌钢管", "group": "steel_galvanized", "default_connection": "by_dn",
                         "basis": "GQI 设计说明默认：镀锌钢管≤DN100 螺纹、>DN100 沟槽；CJJ/T154-2020 4.3.2"},
    "welded_steel": {"name": "焊接钢管", "group": "steel", "default_connection": "by_dn_weld",
                     "basis": "GQI 设计说明默认：采暖/回水系统-焊接钢管≤DN32 螺纹、>DN32 焊接"},
    "seamless_steel": {"name": "无缝钢管", "group": "steel", "default_connection": "焊接连接",
                       "basis": "CJJ/T154-2020：无缝钢管可采用焊接/法兰连接"},
    "stainless_steel": {"name": "薄壁不锈钢管", "group": "steel", "default_connection": "by_dn_stainless",
                        "basis": "CJJ/T154-2020 4.3.4：≤DN100 宜卡压/环压，>DN100 宜卡凸/沟槽/法兰，亦可焊接"},
    "copper": {"name": "铜管", "group": "copper", "default_connection": "焊接连接",
               "basis": "CJJ/T154-2020 4.3.6：铜管宜硬钎焊，也可卡压/卡套"},
    "psp": {"name": "钢塑复合管", "group": "steel_plastic", "default_connection": "by_dn",
            "basis": "钢塑复合管 ≤DN100 螺纹、>DN100 沟槽（常用做法）"},
    "pe_rt": {"name": "PE-RT管", "group": "plastic", "default_connection": "热熔连接", "basis": "塑料管热熔连接"},
    "pe_x": {"name": "PE-X管", "group": "plastic", "default_connection": "卡压式连接", "basis": "PE-X 管卡套/卡压连接"},
    "pb": {"name": "PB管", "group": "plastic", "default_connection": "热熔连接", "basis": "PB 管热熔连接"},
    "pex_al": {"name": "铝塑复合管", "group": "plastic", "default_connection": "卡压式连接", "basis": "铝塑复合管卡压连接"},
    "pc": {"name": "PC阻燃塑料管", "group": "plastic", "default_connection": "套管粘接", "basis": "电气配管 PC 硬质塑料管"},
    "sc": {"name": "SC焊接钢管", "group": "steel", "default_connection": "螺纹/套管连接", "basis": "电气配管 SC 厚壁焊接钢管"},
    "jdg": {"name": "JDG紧定式薄壁钢导管", "group": "steel", "default_connection": "紧定连接", "basis": "电气配管 JDG 紧定式钢导管"},
    "kbg": {"name": "KBG扣压式薄壁钢导管", "group": "steel", "default_connection": "扣压连接", "basis": "电气配管 KBG 扣压式钢导管"},
    "mt": {"name": "MT薄壁金属导管", "group": "steel", "default_connection": "螺纹连接", "basis": "电气配管 MT/EMT 镀锌无牙导线管"},
    "fpc": {"name": "FPC半硬质塑料管", "group": "plastic", "default_connection": "套管连接", "basis": "电气配管 FPC 半硬管"},
}

CONDUIT_TYPE_KEY = {"PC": "pc", "PVC": "pc", "SC": "sc", "JDG": "jdg", "KBG": "kbg",
                    "MT": "mt", "EMT": "mt", "FPC": "fpc", "RC": "sc", "CP": "sc"}


def _clean(spec: Any) -> str:
    s = unicodedata.normalize("NFKC", str(spec or ""))
    s = s.replace("Φ", "Φ").replace("φ", "Φ").replace("Ф", "Φ").replace("Ø", "Φ").replace("ø", "Φ")
    s = s.replace("✕", "×").replace("╳", "×").replace("＊", "×")
    s = re.sub(r"\s*[xX*]\s*(?=\d)", "×", s)
    s = re.sub(r"\s*×\s*", "×", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def nearest_dn_from_outer(outer_mm: Optional[float]) -> Optional[float]:
    if outer_mm is None:
        return None
    od = round(float(outer_mm), 1)
    if od in _OUTER_TO_DN:
        return _OUTER_TO_DN[od]
    # 允许 1mm 以内偏差（例如 Φ114、Φ108 无缝管）
    for k, v in _OUTER_TO_DN.items():
        if abs(k - od) <= 1.0:
            return v
    # 兜底：靠近哪个标准外径就取对应 DN
    best = min(_OUTER_TO_DN.items(), key=lambda kv: abs(kv[0] - od))
    return best[1] if abs(best[0] - od) <= 6.0 else od


def parse_diameter_spec(spec: Any, system: str = "") -> Optional[Dict[str, Any]]:
    """解析管径标注。支持 DN50 / De110 / dn110 / Φ108×4 / D108×4 / PC25 / JDG20 / SC32 等。
    返回 dict：diameter_mm（数值，GQI 直观规格）、dn_mm、outer_mm、wall_mm、label、
    diameter_system、is_conduit、conduit_prefix、raw。无法识别返回 None。
    """
    s = _clean(spec)
    if not s:
        return None
    # 先匹配配管前缀（PC/SC/JDG/KBG/MT/EMT/FPC/PVC/RC/CP），再匹配水管管径前缀
    for m in _DIAMETER_TOKEN_RE.finditer(s):
        prefix = m.group("prefix")
        up = prefix.upper()
        num = float(m.group("num"))
        wall = float(m.group("wall")) if m.group("wall") else None
        raw = m.group(0).replace(" ", "")
        if up in CONDUIT_PREFIXES and prefix not in ("D", "d", "Φ", "φ"):
            return {
                "diameter_mm": num, "dn_mm": num, "outer_mm": num, "wall_mm": wall,
                "label": f"{up}{num:g}{'×' + format(wall, 'g') if wall else ''}",
                "diameter_system": "配管", "is_conduit": True, "conduit_prefix": up,
                "raw": raw,
            }
        if up == "DN" or up == "DE":
            # 区分 DN（大写公称直径）、dn（小写塑料管公称外径）与 De（塑料管公称外径）
            if up == "DN" and prefix == "dn":
                label_prefix, ds = "dn", "dn"
            elif up == "DE":
                label_prefix, ds = "De", "De"
            elif prefix == "dn":
                label_prefix, ds = "dn", "dn"
            elif prefix == "De":
                label_prefix, ds = "De", "De"
            else:
                label_prefix, ds = "DN" if up == "DN" else "dn", "DN" if up == "DN" else "dn"
            is_nominal = (ds == "DN")
            return {
                "diameter_mm": num,
                "dn_mm": num if is_nominal else nearest_dn_from_outer(num),
                "outer_mm": None if is_nominal else num,
                "wall_mm": wall,
                "label": f"{label_prefix}{num:g}{'×' + format(wall, 'g') if wall else ''}",
                "diameter_system": ds,
                "is_conduit": False, "conduit_prefix": "", "raw": raw,
            }
        if up in ("D", "Φ") or prefix in ("Φ", "φ"):
            if prefix == "d" and wall is None:
                # 小写 d 常用于混凝土管内径
                return {
                    "diameter_mm": num, "dn_mm": num, "outer_mm": num, "wall_mm": None,
                    "label": f"d{num:g}", "diameter_system": "d",
                    "is_conduit": False, "conduit_prefix": "", "raw": raw,
                }
            label_prefix = "Φ" if prefix in ("Φ", "φ") else "D"
            # D50 之类若没有壁厚，也可能是管道外径；与 DN 区分保存原标注
            label = f"{label_prefix}{num:g}" + (f"×{wall:g}" if wall else "")
            return {
                "diameter_mm": num, "dn_mm": nearest_dn_from_outer(num), "outer_mm": num,
                "wall_mm": wall, "label": label,
                "diameter_system": "D×t" if wall else "Φ",
                "is_conduit": False, "conduit_prefix": "", "raw": raw,
            }
    # 兜底：排水/给水图中只写裸数字（如 "DN100" 已覆盖；"100" 不猜，避免误识别）
    return None


def detect_material_hint(text: Any) -> Optional[str]:
    s = _clean(text).upper()
    if not s:
        return None
    for key, kws in _MATERIAL_HINTS:
        for kw in kws:
            if kw.upper() in s:
                return key
    return None


def detect_connection_hint(text: Any) -> Optional[str]:
    s = _clean(text)
    if not s:
        return None
    for name, kws in _CONNECTION_HINTS:
        for kw in kws:
            if kw in s:
                return name
    return None


def resolve_connection(type_key: str, dn_mm: Optional[float]) -> Tuple[str, str]:
    """按管材类型 + 公称直径返回（连接方式, 规则依据）。"""
    info = PIPE_TYPES.get(type_key) or PIPE_TYPES["welded_steel"]
    d = float(dn_mm or 0)
    rule = info["default_connection"]
    if rule == "by_dn":  # 镀锌钢管/钢塑复合管
        return ("螺纹连接" if d <= 100 else "沟槽连接"), info["basis"]
    if rule == "by_dn_weld":  # 焊接钢管
        return ("螺纹连接" if d <= 32 else "焊接连接"), info["basis"]
    if rule == "by_dn_stainless":
        return ("卡压式连接" if d <= 100 else "沟槽连接"), info["basis"]
    return rule, info["basis"]


def default_type_for(system: str, subsystem: str = "", parsed: Optional[Dict[str, Any]] = None) -> str:
    sysname = str(system or "")
    sub = str(subsystem or "")
    if sysname in ("给水", "热水", "中水"):
        # 给水标注 Φ/D×t 多为无缝/焊接钢管；De/dn 多为塑料管
        if parsed and parsed.get("diameter_system") in ("D×t", "D", "Φ") and parsed.get("wall_mm"):
            return "welded_steel"
        return "ppr"
    if sysname in ("排水", "雨水", "污水", "废水"):
        if "雨水" in sub and parsed and parsed.get("diameter_system") == "DN":
            # GQI 默认雨水用铸铁/镀锌钢管时以标注材质为准；无材质标注按 PVC-U 保守生成
            return "pvc_u"
        return "pvc_u"
    if sysname == "消防":
        return "galvanized_steel"
    if sysname == "空调水":
        if "冷凝" in sub:
            return "pvc_u"
        return "welded_steel"
    if sysname == "采暖":
        return "welded_steel"
    return "galvanized_steel"


def _outer_for_dn(dn: Optional[float], type_key: str, system: str) -> Optional[float]:
    if dn is None:
        return None
    info = PIPE_TYPES.get(type_key, {})
    group = info.get("group")
    d = float(dn)
    if group in ("steel", "steel_galvanized", "steel_plastic", "cast_iron"):
        return DN_TO_OUTER_STEEL.get(d, d)
    if type_key == "pvc_u" and str(system) in ("排水", "雨水", "污水", "废水"):
        return d  # 排水 PVC-U：DN50/75/110/160 即公称外径
    return DN_TO_OUTER_PLASTIC.get(d, d)


def resolve_pipe_attributes(system: str, subsystem: str = "", spec: Any = "",
                            layer: str = "", name: str = "",
                            material_hint: Optional[str] = None,
                            connection_hint: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """把“系统 + 原图规格 + 图层/名称中的材质/连接线索”解析成完整管道属性。"""
    parsed = parse_diameter_spec(spec, system)
    if not parsed or parsed.get("is_conduit"):
        return None
    text_all = " ".join(str(x or "") for x in (spec, name, layer))
    mh = material_hint or detect_material_hint(text_all)
    # v2.7：material_hint 既接受类型键（galvanized_steel / ppr），也接受中文管材名（镀锌钢管 / 给水用PP-R）
    if mh and mh not in PIPE_TYPES and mh not in CONDUIT_TYPE_KEY.values():
        mapped = None
        for _k, _info in PIPE_TYPES.items():
            if mh == _info["name"] or mh in _info["name"] or _info["name"] in str(mh):
                mapped = _k
                break
        mh = mapped or detect_material_hint(mh)
    ch = connection_hint or detect_connection_hint(text_all)
    type_key = mh if (mh and mh in PIPE_TYPES and mh not in CONDUIT_TYPE_KEY.values()) else default_type_for(system, subsystem, parsed)
    # material_hint 可能来自配管词，这里限定为水管管材
    if mh in ("pc", "sc", "jdg", "kbg", "mt", "fpc"):
        type_key = default_type_for(system, subsystem, parsed)
    info = PIPE_TYPES.get(type_key) or PIPE_TYPES["galvanized_steel"]
    dn = parsed.get("dn_mm")
    outer = parsed.get("outer_mm")
    ds = parsed.get("diameter_system", "")
    if ds in ("De", "dn"):
        # 塑料管按“公称外径”标注：给水 PPR 需 De→DN 对照（De32→DN25）；排水 PVC-U 的 DN 与 De 同值
        outer = parsed.get("outer_mm") or parsed["diameter_mm"]
        if type_key == "pvc_u" and str(system) in ("排水", "雨水", "污水", "废水"):
            dn = outer
        elif info["group"] == "plastic":
            dn = _PLASTIC_OUTER_TO_DN.get(float(outer), nearest_dn_from_outer(outer))
        else:
            dn = nearest_dn_from_outer(outer)
    if dn is None and outer is not None:
        dn = nearest_dn_from_outer(outer)
    if outer is None:
        outer = _outer_for_dn(dn, type_key, system)
    wall = parsed.get("wall_mm")
    if wall is None and info["group"] in ("steel", "steel_galvanized", "steel_plastic") and dn is not None:
        wall = DN_DEFAULT_WALL_STEEL.get(float(dn))
    conn, basis = resolve_connection(type_key, dn)
    if ch:
        conn = ch
        basis = f"图纸标注显式连接方式：{ch}"
    label = parsed.get("label") or (f"DN{dn:g}" if dn is not None else str(spec))
    return {
        "pipe_type": info["name"],
        "pipe_type_key": type_key,
        "material": type_key,
        "material_group": info["group"],
        "material_cn": info["name"],
        "connection": conn,
        "connection_basis": basis,
        "diameter_label": label,
        "diameter_system": parsed.get("diameter_system", "DN"),
        "dn_mm": dn,
        "outer_diameter_mm": outer,
        "wall_thickness_mm": wall,
        "diameter_mm": dn if dn is not None else parsed["diameter_mm"],
        "diameter_source": "原图标注" if label == parsed.get("label") else "系统默认",
        "spec_raw": parsed.get("raw", ""),
    }


def parse_conduit_attributes(spec: Any, text: str = "") -> Optional[Dict[str, Any]]:
    parsed = parse_diameter_spec(spec)
    if not parsed or not parsed.get("is_conduit"):
        return None
    up = parsed["conduit_prefix"]
    type_key = CONDUIT_TYPE_KEY.get(up, "pc")
    info = PIPE_TYPES[type_key]
    wires = 3
    mt = re.search(r"(\d+)\s*根", text or "")
    if mt:
        try:
            wires = max(1, min(12, int(mt.group(1))))
        except Exception:
            wires = 3
    wire_spec = ""
    mw = re.search(r"([A-Z]{1,3}\s*-?\s*\d+(?:\.\d+)?(?:\s*×\s*\d+(?:\.\d+)?)?)", text or "")
    if mw:
        wire_spec = re.sub(r"\s+", "", mw.group(1))
    return {
        "conduit_type": up,
        "conduit_type_cn": info["name"],
        "material": type_key,
        "material_cn": info["name"],
        "material_group": info["group"],
        "connection": info["default_connection"],
        "diameter_label": parsed["label"],
        "dn_mm": parsed["dn_mm"],
        "outer_diameter_mm": parsed["outer_mm"],
        "diameter_mm": parsed["diameter_mm"],
        "wires": wires,
        "wire_spec": wire_spec,
        "spec_raw": parsed.get("raw", ""),
    }


# ---------------------------------------------------------------------------
# 2) 系统 / 子系统判定
# ---------------------------------------------------------------------------

_SYSTEM_LAYER_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("给水", ("给水", "生活给水", "冷水")),
    ("热水", ("热水", "热回水")),
    ("中水", ("中水",)),
    ("排水", ("排水", "污水", "废水", "雨水")),
    ("消防", ("消防", "喷淋", "消火栓", "水喷雾")),
    ("空调水", ("空调水", "冷冻水", "冷却水", "冷凝水")),
    ("采暖", ("采暖", "供暖", "暖水")),
    ("空调风", ("空调风", "送风", "回风")),
    ("防排烟", ("防排烟", "排烟", "加压送风")),
    ("通风", ("通风",)),
    ("火灾报警", ("火灾报警", "消防电", "火灾自动报警")),
    ("弱电", ("弱电", "智能化", "综合布线")),
    ("强电", ("强电", "照明", "动力", "配电")),
]

_PREFIX_SYSTEM_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("JL", ("给水", "给水")), ("JS", ("给水", "给水")), ("J", ("给水", "给水")),
    ("RJ", ("热水", "热水")), ("RL", ("热水", "热水")),
    ("ZJ", ("中水", "中水")), ("ZL", ("中水", "中水")),
    ("WL", ("排水", "污水")), ("W", ("排水", "污水")), ("PL", ("排水", "污水")),
    ("FL", ("排水", "废水")), ("F", ("排水", "废水")),
    ("YL", ("排水", "雨水")), ("Y", ("排水", "雨水")),
    ("TL", ("排水", "通气")),
    ("XL", ("消防", "消火栓")), ("XH", ("消防", "消火栓")),
    ("ZPL", ("消防", "自动喷淋")), ("ZP", ("消防", "自动喷淋")), ("SP", ("消防", "自动喷淋")),
    ("KT", ("空调水", "冷冻水")), ("NL", ("空调水", "冷凝水")), ("LN", ("空调水", "冷凝水")),
    ("RQ", ("采暖", "采暖热水")), ("CN", ("采暖", "采暖热水")),
    ("PY", ("防排烟", "排烟")), ("PF", ("防排烟", "正压送风")), ("SF", ("通风", "送风")),
    ("AL", ("强电", "")), ("RD", ("弱电", "")), ("FAS", ("火灾报警", "")),
]

_PREFIX_RE = re.compile(r"^([A-Za-z]+)[-_]?(\d+)")


def _layer_system(layer: str) -> Tuple[str, str]:
    L = str(layer or "")
    for sysname, kws in _SYSTEM_LAYER_RULES:
        if any(k in L for k in kws):
            sub = ""
            for s in ("消火栓", "自动喷淋", "喷淋", "污水", "废水", "雨水", "通气",
                      "冷凝水", "冷冻水", "冷却水", "热水"):
                if s in L:
                    sub = s
                    break
            return sysname, sub
    return "", ""


def classify_mep_system(layer: str, name: str, title: str = "") -> Tuple[str, str]:
    """综合图层、编号前缀、图名返回 (主系统, 子系统)。
    主系统保持原 v2.6 的 4 类水管（给水/排水/消防/空调水）+ 热水/中水/采暖/风/电；
    子系统细化 消火栓/自动喷淋/污水/废水/雨水/通气/冷凝水/冷冻水/冷却水/热水。
    """
    lsys, lsub = _layer_system(layer)
    prefix = ""
    m = _PREFIX_RE.match(str(name or "").upper())
    if m:
        prefix = m.group(1).upper()
    # 先按编号前缀判断水管大类（当图层泛化如“管线/水”时尤其重要）
    psys = psub = ""
    for p, (s, sub) in _PREFIX_SYSTEM_RULES:
        if prefix == p or (len(p) >= 2 and prefix.startswith(p)):
            psys, psub = s, sub
            break
    # 标题补充（如一层给水系统图）
    tsys, tsub = _layer_system(title)
    if lsys:
        sysname = lsys
        sub = lsub or (psub if psys == lsys else "") or (tsub if tsys == lsys else "")
        # 排水层里按编号细分污水/废水/雨水
        if sysname == "排水" and not sub:
            if prefix in ("WL", "W", "PL"):
                sub = "污水"
            elif prefix in ("FL", "F"):
                sub = "废水"
            elif prefix in ("YL", "Y"):
                sub = "雨水"
            elif prefix in ("TL", "T"):
                sub = "通气"
        if sysname == "消防" and not sub:
            if prefix in ("XL", "XH", "X"):
                sub = "消火栓"
            elif prefix.startswith(("ZP", "SP")):
                sub = "自动喷淋"
        if sysname == "空调水" and not sub:
            if prefix in ("NL", "LN", "N"):
                sub = "冷凝水"
            elif "冷凝" in title or "冷凝" in str(name):
                sub = "冷凝水"
        return sysname, sub
    if psys:
        return psys, psub
    if tsys:
        return tsys, tsub
    # 配管按名称前缀细分强弱电/火灾报警
    if "配管" in str(layer) or prefix in ("AL", "RD", "FAS"):
        up = str(name or "").upper()
        if up.startswith("RD") or "弱电" in str(name):
            return "弱电", ""
        if up.startswith("FAS") or "火灾" in str(name):
            return "火灾报警", ""
        return "强电", ""
    return "强电", ""


def category_for_pipe(system: str, subsystem: str = "") -> str:
    return {
        "给水": "给水管道", "热水": "热水管道", "中水": "中水管道",
        "排水": "排水管道", "消防": "消防管道", "空调水": "空调水管道",
        "采暖": "采暖管道",
    }.get(system, "给水管道")


def gqi_professional_group(system: str) -> str:
    """GQI 单专业 DXF 分组：给排水 / 消防 / 暖通 / 电气。"""
    if system in ("给水", "热水", "中水", "排水"):
        return "给排水"
    if system == "消防":
        return "消防"
    if system in ("空调水", "采暖", "空调风", "防排烟", "通风"):
        return "暖通"
    if system in ("强电", "弱电", "火灾报警"):
        return "电气"
    return "其他"


def gqi_layer_for_pipe(system: str) -> str:
    return {"给水": "GQI-给水", "热水": "GQI-给水", "中水": "GQI-给水",
            "排水": "GQI-排水", "消防": "GQI-消防",
            "空调水": "GQI-空调水", "采暖": "GQI-空调水"}.get(system, "GQI-给水")


def gqi_system_type(system: str, subsystem: str = "") -> str:
    """GQI 水系统图“系统类型”建议值。"""
    if system == "排水":
        return {"污水": "污水系统", "废水": "废水系统", "雨水": "雨水系统", "通气": "通气系统"}.get(subsystem, "排水系统")
    if system == "消防":
        return {"消火栓": "消火栓系统", "自动喷淋": "自动喷淋系统"}.get(subsystem, "消防系统")
    if system == "空调水":
        return {"冷凝水": "冷凝水系统", "冷冻水": "冷冻水系统", "冷却水": "冷却水系统"}.get(subsystem, "空调水系统")
    return {"给水": "给水系统", "热水": "热水系统", "中水": "中水系统",
            "采暖": "采暖系统"}.get(system, f"{system}系统")


# ---------------------------------------------------------------------------
# 2.5) 立管标注解析：平面“编号+管径+立管 @轴号” / 系统图“编号+管径+起终标高”
# ---------------------------------------------------------------------------

RISER_PREFIX_RE = re.compile(
    r"^(?:JL|RJ|ZJ|WL|YL|XL|ZPL|XH|PL|FL|TL|NL|KT|ZP|SP|RQ|CN|WP|XP|JLQ|GS|FZ|PY|PF|SQ|RL|Z|Y|W)[-_]?\d",
    re.I,
)
_RE_RISER_PLAN = re.compile(r"^(?P<name>\S+)\s+(?P<rest>.+?)\s*@\s*(?P<grid>[A-Za-z]\d+)\s*$")
_RE_RISER_RANGE = re.compile(
    r"^(?P<name>\S+)\s+(?P<rest>.+?)\s+(?P<z1>-?\d+(?:\.\d+)?)\s*(?:m)?\s*[~～至到]\s*"
    r"(?P<z2>-?\d+(?:\.\d+)?)\s*(?:m)?(?:\s*(?P<tail>.*))?$"
)
_RE_RISER_H = re.compile(
    r"^(?P<name>\S+)\s+(?P<rest>.+?)\s+H\s*=\s*(?P<h>\d+(?:\.\d+)?)\s*(?:m)?(?:\s*(?P<tail>.*))?$", re.I)


def parse_riser_plan_marker(text: Any) -> Optional[Dict[str, Any]]:
    """解析平面图立管标注，如 `JL-1 DN50 立管 @A1`、`WL-1 De110 立管 @B1`。
    GQI 在平面图用“系统编号 + 圆圈”识别立管，本函数把文字标注转成可建模参数。"""
    t = _clean(text)
    if "立管" not in t and "RISER" not in t.upper():
        return None
    m = _RE_RISER_PLAN.match(t)
    grid = ""
    rest = t
    if m:
        name, rest, grid = m.group("name"), m.group("rest"), m.group("grid").upper()
    else:
        name = t.split()[0]
        rest = t[len(name):].strip()
    if not (RISER_PREFIX_RE.match(name) or re.match(r"^[A-Za-z]+[-_]?\d+", name)):
        return None
    hints = re.sub(r"(?i)\briser\b|立管", " ", rest)
    hints = re.sub(r"@\s*[A-Za-z]\d+", " ", hints).strip()
    parsed = parse_diameter_spec(hints)
    if not parsed:
        return None
    return {"name": name, "spec": hints, "grid": grid, "rest": rest,
            "material_hint": detect_material_hint(rest), "connection_hint": detect_connection_hint(rest)}


def parse_riser_system_line(text: Any) -> Optional[Dict[str, Any]]:
    """解析系统图立管标注（不依赖轴网坐标），如：
       `JL-1 DN50 0.000~15.000 立管`、`WL-1 De110 -0.600~15.000`
       `XL-1 DN100 H=15.0 立管`
    返回 name/spec/z1/z2/rest/hints；无法识别返回 None。"""
    t = _clean(text)
    if any(k in t for k in ("示意", "仅示意")):
        return None
    if not RISER_PREFIX_RE.match(t.split()[0] if t.split() else ""):
        return None
    m = _RE_RISER_RANGE.match(t)
    if m:
        name, rest = m.group("name"), m.group("rest")
        z1, z2 = float(m.group("z1")), float(m.group("z2"))
        tail = m.group("tail") or ""
        if abs(z2 - z1) < 0.5:
            return None
        parsed = parse_diameter_spec(rest)
        if not parsed or parsed.get("is_conduit"):
            return None
        return {"name": name, "spec": rest, "z1": min(z1, z2), "z2": max(z1, z2),
                "tail": tail, "material_hint": detect_material_hint(rest + " " + tail),
                "connection_hint": detect_connection_hint(rest + " " + tail)}
    m = _RE_RISER_H.match(t)
    if m:
        name, rest = m.group("name"), m.group("rest")
        parsed = parse_diameter_spec(rest)
        if not parsed or parsed.get("is_conduit"):
            return None
        return {"name": name, "spec": rest, "z1": 0.0, "z2": float(m.group("h")),
                "tail": m.group("tail") or "", "material_hint": detect_material_hint(rest),
                "connection_hint": detect_connection_hint(rest)}
    return None


# ---------------------------------------------------------------------------
# 3) 通用导出辅助
# ---------------------------------------------------------------------------

def spec_label(el: Dict[str, Any]) -> str:
    """返回构件在 DXF/CSV/GQI 中使用的规格标注原样（DN/De/Φ×t/PC/JDG...）。"""
    g = el.get("geometry") or {}
    if g.get("diameter_label"):
        return str(g["diameter_label"])
    if el.get("kind") == "conduit":
        p = g.get("conduit_type") or el.get("conduit_type") or "PC"
        d = g.get("diameter_mm", 20)
        return f"{p}{float(d):g}"
    d = g.get("diameter_mm", 100.0)
    return f"DN{float(d):g}"


def material_display(el: Dict[str, Any]) -> str:
    return str(el.get("material_cn") or el.get("material") or "")


def is_riser(el: Dict[str, Any]) -> bool:
    if el.get("is_riser"):
        return True
    g = el.get("geometry") or {}
    if el.get("kind") not in ("pipe", "conduit"):
        return False
    horizontal = ((float(g.get("x2", 0)) - float(g.get("x1", 0))) ** 2 +
                  (float(g.get("y2", 0)) - float(g.get("y1", 0))) ** 2) ** 0.5
    vertical = abs(float(g.get("z2", 0)) - float(g.get("z1", 0)))
    return horizontal < 0.05 and vertical > 0.5


def covered_storeys_for(elev_range: Tuple[float, float], storeys: Iterable[Dict[str, Any]]) -> List[str]:
    z1, z2 = min(elev_range), max(elev_range)
    out: List[str] = []
    for s in storeys:
        e0 = float(s.get("elevation", 0.0))
        e1 = e0 + float(s.get("height", 0.0))
        if e1 > z1 + 0.05 and e0 < z2 - 0.05:
            out.append(s["id"])
    return out


def riser_rows(pipe_elements: Iterable[Dict[str, Any]], storeys: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """生成 GQI 水系统图立管表（对应 GQI 窗口列：系统编号/构件名称/管道规格/起点标高/终点标高/系统类型）。"""
    sname = {s["id"]: s.get("name", s["id"]) for s in (storeys or [])}
    rows: List[Dict[str, Any]] = []
    for e in pipe_elements:
        if not is_riser(e):
            continue
        g = e.get("geometry") or {}
        z1, z2 = float(g.get("z1", 0.0)), float(g.get("z2", 0.0))
        lo, hi = min(z1, z2), max(z1, z2)
        spans = e.get("spans_storeys") or (covered_storeys_for((lo, hi), storeys or []))
        rs = e.get("riser_source") or {}
        status = "平面图↔系统图已对应" if rs.get("plan") and rs.get("system") else (
            "缺系统图立管参数（按平面立管单层生成）" if rs.get("plan") else "缺平面立管标记（按系统图轴网兜底）")
        rows.append({
            "序号": len(rows) + 1,
            "系统类型": gqi_system_type(e.get("system", ""), e.get("subsystem", "")),
            "系统": e.get("system", ""),
            "子系统": e.get("subsystem", ""),
            "系统编号": e.get("system_no") or e.get("riser_id") or e.get("name", ""),
            "立管名称": e.get("name", ""),
            "构件名称": e.get("pipe_type") or e.get("material_cn") or e.get("material", ""),
            "管道规格(mm_GQI数值)": g.get("diameter_mm", ""),
            "原图管径标注": spec_label(e),
            "管径体系": g.get("diameter_system", ""),
            "公称直径DN(mm)": g.get("dn_mm", g.get("diameter_mm", "")),
            "外径(mm)": g.get("outer_diameter_mm", ""),
            "壁厚(mm)": g.get("wall_thickness_mm", ""),
            "材质": material_display(e),
            "连接方式": e.get("connection", ""),
            "起点标高(m)": round(lo, 3),
            "终点标高(m)": round(hi, 3),
            "立管高度(m)": round(hi - lo, 3),
            "服务楼层": "/".join(sname.get(s, s) for s in spans),
            "服务楼层ID": "/".join(spans),
            "平面X(m)": round(float(g.get("x1", 0.0)), 3),
            "平面Y(m)": round(float(g.get("y1", 0.0)), 3),
            "平面轴网": e.get("riser_grid") or e.get("grid_label") or "",
            "平面标记": "有" if rs.get("plan") else "缺失",
            "系统图立管": "有" if rs.get("system") else "缺失",
            "对应状态": status,
            "GQI建议布置方式": "水系统图→提取立管→按系统编号+平面圆智能布置/手动布置",
            "来源图": e.get("source", {}).get("drawing_no", ""),
            "备注": e.get("riser_note", ""),
        })
    return rows


def pipe_schedule_rows(pipe_elements: Iterable[Dict[str, Any]], qall: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """按 系统/管材/管径/连接方式 汇总，生成 GQI 新建构件建议表。"""
    by_id: Dict[str, float] = {}
    if qall:
        be = qall.get("by_element") or {}
        if isinstance(be, dict):
            # quantities.json 结构：by_element = {element_id: {length_m: ...}}
            for eid, qv in be.items():
                if isinstance(qv, dict):
                    by_id[str(eid)] = float(qv.get("length_m", qv.get("length", 0.0)) or 0.0)
        else:
            for it in be:
                if isinstance(it, dict) and it.get("id"):
                    by_id[str(it["id"])] = float(it.get("length_m", it.get("length", 0.0)) or 0.0)
    groups: Dict[Tuple[str, ...], Dict[str, Any]] = {}
    for e in pipe_elements:
        if e.get("kind") != "pipe":
            continue
        g = e.get("geometry") or {}
        riser = is_riser(e)
        key = (e.get("system", ""), e.get("subsystem", ""), e.get("pipe_type") or material_display(e),
               spec_label(e), e.get("connection", ""))
        gr = groups.setdefault(key, {"segments": 0, "risers": 0, "horiz": 0,
                                     "horiz_len": 0.0, "riser_len": 0.0,
                                     "dn": g.get("dn_mm", g.get("diameter_mm", "")),
                                     "od": g.get("outer_diameter_mm", ""),
                                     "wall": g.get("wall_thickness_mm", ""),
                                     "labels": set(), "basis": e.get("connection_basis", "")})
        gr["segments"] += 1
        gr["risers"] += 1 if riser else 0
        gr["horiz"] += 0 if riser else 1
        if e.get("id") in by_id:
            seg_len = by_id[e["id"]]
        else:
            seg_len = ((float(g.get("x2", 0)) - float(g.get("x1", 0))) ** 2 +
                       (float(g.get("y2", 0)) - float(g.get("y1", 0))) ** 2 +
                       (float(g.get("z2", 0)) - float(g.get("z1", 0))) ** 2) ** 0.5
        if riser:
            gr["riser_len"] += seg_len
        else:
            gr["horiz_len"] += seg_len
        gr["labels"].add(g.get("diameter_system", ""))
    rows: List[Dict[str, Any]] = []
    for i, (key, gr) in enumerate(sorted(groups.items()), 1):
        system, sub, ptype, dlabel, conn = key
        gqi_name = f"GSG-{i:02d} {ptype}-{dlabel}"
        total = gr["horiz_len"] + gr["riser_len"]
        rows.append({
            "序号": i,
            "系统": system,
            "子系统": sub,
            "GQI系统类型": gqi_system_type(system, sub),
            "管道类型(材质)": ptype,
            "连接方式": conn,
            "原图管径标注": dlabel,
            "管径体系": "/".join(sorted(x for x in gr["labels"] if x)),
            "公称直径DN(mm)": gr["dn"],
            "外径(mm)": gr["od"],
            "壁厚(mm)": gr["wall"],
            "管段数": gr["segments"],
            "水平段数": gr["horiz"],
            "其中立管数": gr["risers"],
            "水平管长度(m)": round(gr["horiz_len"], 3),
            "立管长度(m)": round(gr["riser_len"], 3),
            "总长度(m)": round(total, 3),
            "GQI新建构件建议名称": gqi_name,
            "规则依据": gr["basis"],
        })
    return rows


def design_note_rows(pipe_elements: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """生成 GQI「设计说明信息」默认规则建议表（系统-材质-管径条件-连接方式）。"""
    agg: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for e in pipe_elements:
        if e.get("kind") != "pipe":
            continue
        sysname = e.get("system", "")
        sub = e.get("subsystem", "")
        gtype = gqi_system_type(sysname, sub)
        ptype = e.get("pipe_type") or material_display(e)
        conn = e.get("connection", "")
        dn = float((e.get("geometry") or {}).get("dn_mm") or (e.get("geometry") or {}).get("diameter_mm") or 0)
        cond = "全部管径"
        if ptype == "镀锌钢管":
            cond = "≤DN100" if dn <= 100 else ">DN100"
        elif ptype == "焊接钢管":
            cond = "≤DN32" if dn <= 32 else ">DN32"
        elif ptype == "薄壁不锈钢管":
            cond = "≤DN100" if dn <= 100 else ">DN100"
        form = "立管" if is_riser(e) else "全部"
        key = (gtype, ptype, cond, conn)
        gr = agg.setdefault(key, {"form": set(), "count": 0, "basis": e.get("connection_basis", "")})
        gr["form"].add(form)
        gr["count"] += 1
    rows: List[Dict[str, Any]] = []
    for i, ((gtype, ptype, cond, conn), gr) in enumerate(sorted(agg.items()), 1):
        rows.append({
            "序号": i,
            "系统类型": gtype,
            "管道形式": "全部" if "全部" in gr["form"] else "立管",
            "材质": ptype,
            "管径条件": cond,
            "连接方式": conn,
            "适用构件数": gr["count"],
            "依据说明": gr["basis"],
            "GQI操作对应": "GQI 工程设置→设计说明信息：按“系统类型-材质-管径范围-连接方式”逐行核对/调整",
        })
    return rows