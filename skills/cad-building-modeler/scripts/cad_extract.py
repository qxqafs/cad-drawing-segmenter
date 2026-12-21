#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cad_extract.py — 从 cad-drawing-segmenter 输出目录提取构件参数，生成 model.json（v2.8.0）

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
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from model_schema import VERSION, CATEGORY_MAP, DEFAULT_SETTINGS  # noqa: E402
from quantities import parse_stirrup  # noqa: E402
import civil_rules  # noqa: E402
import mep_rules  # noqa: E402

RE_COL = re.compile(r"^([A-Za-z]+\d+)(?:\([^)]*\))?\s+(\d+)×(\d+)\s+(.+?)\s*@([A-Za-z]\d+)$")
RE_PILE = re.compile(r"^([A-Za-z]+\d+)\s+D(\d+)\s+L(\d+)\s+@([A-Za-z]\d+)$")
RE_FOOT = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)×(\d+)(?:\s+(.+?))?\s+@([A-Za-z]\d+)$")
RE_BEAM = re.compile(r"^([A-Za-z]+\d+)(?:\(([^)]+)\))?\s+(\d+)×(\d+)\s+(.+?)\s+@([A-Za-z]\d+)-([A-Za-z]\d+)$")
RE_SLAB = re.compile(r"^([A-Za-z]+\d+)\s+h=(\d+)\s+(.+)\s+@([A-Za-z]\d+)-([A-Za-z]\d+)$")
RE_WALL = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)\s+(\d+(?:\.\d+)?)\s*(.*?)@([A-Za-z]\d+)-([A-Za-z]\d+)$")
RE_OPEN = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)\s+@([A-Za-z]\d+)(?:-([A-Za-z]\d+))?$")
RE_STAIR = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)\s+(\d+)\s+@([A-Za-z]\d+)$")
RE_MEP_LINEAR = re.compile(r"^(\S+)\s+(.+?)\s+([A-Za-z]\d+)\(([-\d.]+)\)\s*-\s*([A-Za-z]\d+)\(([-\d.]+)\)$")
RE_EQUIP = re.compile(r"^(\S+)\s+(\S+)\s+(\d+)×(\d+)×(\d+)\s+@([A-Za-z]\d+)(?:\s+z=([-\d.]+))?$")
RE_VALVE = re.compile(r"^(\S+)\s+DN(\d+)\s+@([A-Za-z]\d+)(?:\s+z=([-\d.]+))?$")
# v2.3 兼容真实图纸：允许悬挑跨号 KL1(2A)、无 @轴号（按坐标就近推断）、多行集中标注
RE_BEAM_ANY = re.compile(r"^([A-Za-z]+\d+)(?:\(([^)]+)\))?\s+(\d+)×(\d+)(?:\s+(.*))?$")
RE_BEAM_HEAD = re.compile(r"^([A-Za-z]+\d+)\(([^)]+)\)\s+(\d+)×(\d+)$")
RE_COL_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)(?:\([^)]*\))?\s+(\d+)×(\d+)\s+(.+)$")
RE_PILE_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)\s+D(\d+)\s+L(\d+)(?:\s+(.*))?$")
RE_FOOT_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)×(\d+)(?:\s+(.+))?$")
RE_SLAB_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)\s+h=(\d+)(?:\s+(.*))?$")
RE_WALL_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)\s+(\d+(?:\.\d+)?)\s*(.*)$")
RE_OPEN_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)(?:\s+(.*))?$")
RE_EQUIP_NOANCHOR = re.compile(r"^(\S+)\s+(\S+)\s+(\d+)×(\d+)×(\d+)(?:\s+z=([-\d.]+))?$")
RE_VALVE_NOANCHOR = re.compile(r"^(\S+)\s+DN(\d+)(?:\s+z=([-\d.]+))?$")
RE_MEP_NOSPAN = re.compile(r"^(\S+)\s+(.+)$")
RE_STAIR_NOANCHOR = re.compile(r"^([A-Za-z]+\d+)\s+(\d+)×(\d+)\s+(\d+)(?:\s+.*)?$")
RE_FLOOR_ROW = re.compile(
    r"^(BASE|B0|基础层|F?(\d{1,2})F?|RF|屋面层|屋面|屋顶层)\s+(-?(?:\d+(?:\.\d+)?))\s+(\d+(?:\.\d+)?)$", re.I)
REBAR_TOK = re.compile(r"(?:[A-D]?\d+[A-D]\d+|\d*[A-D]\d+@\d+)", re.I)

CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
CN_FLOOR_NAME = {1: "一层", 2: "二层", 3: "三层", 4: "四层", 5: "五层", 6: "六层",
                 7: "七层", 8: "八层", 9: "九层", 10: "十层"}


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


def normalize_cad_text(raw: Any) -> str:
    """归一化 CAD 标注：全角→半角、钢筋符号/%% 码、乘号 x/X/*、@ 与 = 空格、h=/DN/PC 等。
    例：ＫＬ１（２Ａ） ３００＊７００  %%1328@100/200(2)  →  KL1(2A) 300×700  C8@100/200(2)
    """
    s = unicodedata.normalize("NFKC", str(raw or ""))
    for a, b in (("%%130", "A"), ("%%131", "B"), ("%%132", "C"), ("%%133", "D"),
                 ("%%c", "C"), ("%%C", "C")):
        s = s.replace(a, b)
    # v2.7：钢筋符号 Φ 与管外径 Φ 区分——带壁厚（Φ108×4）或 ≥50 的保留为 Φ（管道外径），
    # 其余（Φ8@200、%%13225 等）仍按钢筋符号归一为 C，保持既有梁柱配筋识别兼容。
    def _phi_repl(m):
        num = float(m.group(1))
        tail = m.group(0)[m.end(1) - m.start(0):]
        is_pipe = num >= 50 or bool(re.search(r"[×xX*]", tail))
        return ("Φ" if is_pipe else "C") + m.group(1) + tail
    s = re.sub(r"[ΦφФØø⌀∅]\s*(\d+(?:\.\d+)?)(?:\s*[×xX*]\s*\d+(?:\.\d+)?)?", _phi_repl, s)
    s = s.replace("✕", "×").replace("╳", "×").replace("＊", "×")
    s = re.sub(r"(?<=\d)\s*[xX*]\s*(?=\d)", "×", s)
    s = re.sub(r"\s*×\s*", "×", s)
    # @ 后接轴号（字母+数字）时保留前导空格（GTJ 标注约定 "文字 @A1-B2"）；箍筋 C8@100 保持紧凑
    s = re.sub(r"\s*@\s*(?=[A-Za-z]+\d+(?:-|\)|\s|$))", " @", s)
    s = re.sub(r"\s*@\s*(?![A-Za-z]+\d+(?:-|\)|\s|$))", "@", s)
    s = re.sub(r"\s*=\s*", "=", s)
    # v2.7：管径/配管前缀紧凑化，支持 DN50 / De110 / dn110×3.2 / Φ108×4 / D108×4 / JDG20 / KBG20 / SC32 / MT20
    s = re.sub(r"\b(DN|De|dn|PC|SC|MT|JDG|KBG|EMT|FPC|PVC|RC|CP)\s+(?=\d)", r"\1", s, flags=re.I)
    s = re.sub(r"\bde\s*(?=\d)", "De", s)
    s = re.sub(r"Φ\s+(?=\d)", "Φ", s)
    s = re.sub(r"\bh\s*=\s*", "h=", s)
    s = re.sub(r"\b([DL])\s+(?=\d)", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


# v2.4：图层语义与图纸范围门控（参考 BV1AAkpzZEJb “按图层语义归类 + 发现误判后改规则重跑”）
# 这些图层属于内装/详图/说明/表格，不是主模型构件，返回 ignore 哨兵（不会再用文字形态回退猜角色）
IGNORE_LAYER_KEYWORDS = (
    "内装", "装修", "装饰", "家具", "洁具", "吊顶", "天花", "铺装", "地面", "墙面", "立面",
    "图框", "图签", "图名", "设计说明", "说明", "做法表", "材料表", "门窗表", "门窗大样",
    "大样", "详图", "节点", "剖面", "索引", "尺寸",
)

# 图名/图种中出现即不参与主模型自动提取的图纸（零误判优先；对应构件从各层平面/配筋图取）
NON_MODEL_TITLE_KEYWORDS = (
    "内装", "精装", "装修", "装饰", "室内设计", "家具", "洁具", "吊顶", "天花", "铺装",
    "背景墙", "立面", "剖面", "大样", "详图", "节点", "系统图", "原理图", "系统示意",
    "门窗表", "材料表", "做法表", "构件表", "配筋表", "设计说明", "总说明",
)

STRUCT_COLUMN_PREFIX = re.compile(r"^(?:KZ|KZZ|GZ|AZ|AZZ|DZ|YBZ|GBZ|GHJ|ZJZ|QZ|ZAZ)\d+")
STRUCT_WALL_PREFIX = re.compile(r"^(?:JLQ|MQ|WQ|GQ|QZ|Q)\d+")
STRUCT_BEAM_PREFIX = re.compile(r"^(?:WKL|KL|JCL|JC|LL|QL|GL|XL|L)\d+")
STRUCT_FOOT_PREFIX = re.compile(r"^(?:DJ|TJ|FB|CT|ZH|JCT|FJ|JZ)\d+")
OPENING_PREFIX = re.compile(r"^(?:TLM|FM|M|FC|LC|GC|C)\d+")
MEP_PIPE_PREFIX = re.compile(r"^(?:JL|RL|WL|YL|XL|PL|ZPL|XP|SP|WP|NL|FL|DQ|GY|RQ|XH|ZP|FP|PY|PF|J[LF]|[RWXYZ]L)[-_]?\d", re.I)


def _layer_role(layer: str) -> Optional[str]:
    """把图层名归一为构件角色：兼容标准 GTJ/GQI 图层，也兼容真实图纸常见中文图层名。
    v2.4 新增：ignore 哨兵（内装/详图/说明层）、墙柱/梁板混层角色（交给文字形态解析）。"""
    L = str(layer or "")
    U = L.upper()
    if not L:
        return None
    if U.startswith("GQI") or "GQI-" in U:
        if any(k in L for k in ("设备",)):
            return "equipment"
        if "阀门" in L:
            return "valve"
        return "mep"
    if any(k in L for k in IGNORE_LAYER_KEYWORDS):
        return "ignore"
    if "原位" in L:
        return "beam_original"
    if "基础梁" in L:
        return "foundation_beam"
    if any(k in L for k in ("基础", "承台", "桩")):
        return "footing"
    if "楼梯" in L:
        return "stair"
    if "轴" in L:
        return "grid"
    if "阀门" in L:
        return "valve"
    if "设备" in L:
        return "equipment"
    if "门窗" in L:
        if "门" in L and "窗" not in L:
            return "door"
        if "窗" in L and "门" not in L:
            return "window"
        return "opening"
    if "门" in L:
        return "door"
    if "窗" in L:
        return "window"
    # 混层：墙柱 / 梁板 / 多类型平法标注 → 不武断归为墙或梁，交给 _role_from_text 按标注语法判定
    roles_here: List[str] = []
    if "板" in L:
        roles_here.append("slab")
    if "梁" in L:
        roles_here.append("beam")
    if "墙" in L:
        roles_here.append("wall")
    if "柱" in L:
        roles_here.append("column")
    if len(roles_here) >= 3:
        return "multi"
    if len(roles_here) == 2:
        s = set(roles_here)
        if s == {"wall", "column"}:
            return "wall_column"
        if s == {"beam", "slab"}:
            return "beam_slab"
        return "multi"
    if "梁" in L:
        return "beam"
    if "板" in L:
        return "slab"
    if "墙" in L:
        return "wall"
    if "柱" in L:
        return "column"
    if any(k in L for k in ("给水", "排水", "消防", "空调水", "空调风", "防排烟", "通风",
                             "强电", "弱电", "火灾报警", "配管", "桥架", "风管")):
        return "mep"
    return None


def _role_from_text(txt: str) -> Optional[str]:
    """仅凭标注语法推断构件角色（图层为空、为 0 或为墙柱/梁板混层时使用，保守优先）。"""
    t = str(txt or "").strip()
    if not t:
        return None
    m_slab = RE_SLAB.match(t) or RE_SLAB_NOANCHOR.match(t)
    if m_slab and "h=" in t:
        return "slab"
    if RE_STAIR.match(t) or RE_STAIR_NOANCHOR.match(t):
        return "stair"
    if RE_PILE.match(t) or RE_PILE_NOANCHOR.match(t):
        return "footing"
    if RE_FOOT.match(t) or RE_FOOT_NOANCHOR.match(t):
        return "footing"
    m_open = RE_OPEN.match(t) or RE_OPEN_NOANCHOR.match(t)
    if m_open and OPENING_PREFIX.match(m_open.group(1).upper()):
        up = m_open.group(1).upper()
        if up.startswith(("C", "FC", "LC", "GC")):
            return "window"
        return "door" if up.startswith(("M", "FM", "TLM")) else None
    if RE_WALL.match(t) or RE_WALL_NOANCHOR.match(t):
        mw = RE_WALL.match(t) or RE_WALL_NOANCHOR.match(t)
        if mw and STRUCT_WALL_PREFIX.match(mw.group(1).upper()):
            return "wall"
    if STRUCT_FOOT_PREFIX.match(t.split()[0].upper()) and ("×" in t or t.upper().split()[0].startswith(("ZH", "JZ"))):
        return "footing"
    m_col = RE_COL.match(t) or RE_COL_NOANCHOR.match(t)
    if m_col and STRUCT_COLUMN_PREFIX.match(m_col.group(1).upper()):
        return "column"
    m_beam = RE_BEAM.match(t) or RE_BEAM_ANY.match(t)
    if m_beam and STRUCT_BEAM_PREFIX.match(m_beam.group(1).upper()):
        up = m_beam.group(1).upper()
        return "foundation_beam" if up.startswith(("JCL", "JC")) else "beam"
    # 安装：仅对明确的管线/设备/阀门语法回退，避免把普通说明文字当 MEP
    if mep_rules.parse_riser_plan_marker(t) or mep_rules.parse_riser_system_line(t):
        return "mep"
    if RE_MEP_LINEAR.match(t):
        return "mep"
    parts = t.split(None, 1)
    if len(parts) == 2 and (MEP_PIPE_PREFIX.match(parts[0]) or parts[0].upper().startswith(("AL", "RD", "FAS"))):
        if mep_rules.parse_diameter_spec(parts[1]):
            return "mep"
    if RE_EQUIP.match(t) or RE_EQUIP_NOANCHOR.match(t):
        return "equipment"
    if RE_VALVE.match(t) or RE_VALVE_NOANCHOR.match(t):
        return "valve"
    return None


def _sheet_scope(cls: Dict[str, Any]) -> Dict[str, Any]:
    """按图种/图名/专业返回该图纸允许提取的构件角色集合（v2.4 误判门控）。
    原则：主模型只从“各层平面/配筋/基础平面”提取；内装子图、详图、节点、总说明、
    系统图/原理图不产出主模型构件，所有被拦截标注可统计、可追溯、可重跑。"""
    code = str(cls.get("drawing_type_code") or "").strip()
    title = str(cls.get("title") or "")
    dtype = str(cls.get("drawing_type") or "")
    disc = str(cls.get("discipline") or "")
    text = title + " " + dtype

    # 标题级硬门控：内装/详图/系统图等，即使被图种规则误判为 arch_floor_plan 也直接跳过
    for kw in NON_MODEL_TITLE_KEYWORDS:
        if kw in text:
            if kw in ("系统图", "原理图", "系统示意"):
                kind = "mep_system"
                allowed = frozenset({"mep", "equipment", "valve"})
                restriction = "系统图仅接收带轴线/标高差的竖向立管与设备，拒绝平面水平管段与示意图文字"
            elif kw in ("内装", "精装", "装修", "装饰", "室内设计", "家具", "洁具", "吊顶", "天花", "铺装", "背景墙"):
                kind = "interior_detail"
                allowed = frozenset()
                restriction = ""
            elif kw in ("节点", "大样", "详图"):
                kind = "node_detail"
                allowed = frozenset()
                restriction = ""
            else:
                kind = "detail_or_notes"
                allowed = frozenset()
                restriction = ""
            out = {"kind": kind, "allowed_roles": allowed,
                   "reason": (restriction if restriction else f"图名/图种含“{kw}”，非主模型平面图，跳过自动提取")}
            if restriction:
                out["restriction"] = restriction
            return out

    if code == "struct_column_plan":
        return {"kind": "struct_column_plan", "allowed_roles": frozenset({"column"}),
                "reason": "柱平法施工图：仅柱"}
    if code == "struct_wall_column_plan":
        return {"kind": "struct_wall_column_plan", "allowed_roles": frozenset({"column", "wall"}),
                "reason": "墙柱平法施工图：仅墙、柱"}
    if code == "struct_beam_plan":
        return {"kind": "struct_beam_plan", "allowed_roles": frozenset({"beam", "beam_original"}),
                "reason": "梁平法施工图：仅梁及原位标注"}
    if code == "struct_slab_plan":
        return {"kind": "struct_slab_plan", "allowed_roles": frozenset({"slab"}),
                "reason": "板平法施工图：仅板"}
    if code == "struct_beam_slab_plan":
        return {"kind": "struct_beam_slab_plan", "allowed_roles": frozenset({"beam", "beam_original", "slab"}),
                "reason": "梁板平法施工图：仅梁、板"}
    if code in ("struct_plan_layout", "struct_generic_plan"):
        return {"kind": "struct_plan_layout", "allowed_roles": frozenset({"column", "beam", "beam_original", "slab", "wall"}),
                "reason": "结构平面布置图：仅结构墙柱梁板"}
    if code in ("struct_foundation_plan", "struct_pile_plan", "struct_pile_cap"):
        return {"kind": "struct_foundation_plan", "allowed_roles": frozenset({"footing", "foundation_beam"}),
                "reason": "基础/桩平面图：仅基础、承台/桩、基础梁"}
    if code in ("struct_stair_detail", "struct_column_detail", "struct_foundation_detail",
                "struct_node_detail", "struct_section", "struct_general_notes"):
        return {"kind": "struct_detail_or_notes", "allowed_roles": frozenset(),
                "reason": f"结构详图/总说明（{code}），不参与轴网定位自动提取"}
    if code == "arch_floor_plan":
        return {"kind": "arch_plan", "allowed_roles": frozenset({"wall", "door", "window", "opening", "stair"}),
                "reason": "建筑平面图：仅墙、门窗洞、楼梯"}
    if code == "arch_roof_plan":
        return {"kind": "arch_plan", "allowed_roles": frozenset({"wall", "door", "window", "opening"}),
                "reason": "屋顶平面图：仅墙、门窗洞"}
    if code in ("arch_stair_detail", "arch_window_door", "arch_elevation", "arch_section",
                "arch_general_notes", "arch_fire_zone", "arch_site_plan"):
        return {"kind": "arch_detail_or_notes", "allowed_roles": frozenset(),
                "reason": f"建筑详图/说明/立面剖面（{code}），不产出主模型构件"}

    # 安装：同一 dynamic code 同时覆盖平面/系统/详图，必须结合图名判断“平面图/布置图”
    is_mep_plan_code = code in ("plumb_dynamic", "hvac_dynamic", "elec_dynamic") or (
        code == "generic_plan" and disc in ("给排水", "电气", "暖通", "消防"))
    if is_mep_plan_code:
        if any(k in text for k in ("平面图", "布置图")) and not any(k in text for k in ("系统图", "原理图", "详图", "大样")):
            return {"kind": "mep_plan", "allowed_roles": frozenset({"mep", "equipment", "valve"}),
                    "reason": "安装专业平面图：仅管线/设备/阀门"}
        return {"kind": "mep_non_plan", "allowed_roles": frozenset(),
                "reason": "安装系统图/原理图/详图/无平面图字样，跳过自动提取"}

    if code == "generic_plan":
        if disc == "结构":
            return {"kind": "struct_plan_layout", "allowed_roles": frozenset({"column", "beam", "beam_original", "slab", "wall"}),
                    "reason": "通用结构平面图：仅结构墙柱梁板"}
        if disc == "建筑":
            return {"kind": "arch_plan", "allowed_roles": frozenset({"wall", "door", "window", "opening", "stair"}),
                    "reason": "通用建筑平面图：仅墙、门窗洞、楼梯"}
        return {"kind": "mep_plan", "allowed_roles": frozenset({"mep", "equipment", "valve"}),
                "reason": "通用安装平面图：仅管线/设备/阀门"}
    if code in ("generic_system",):
        return {"kind": "mep_system", "allowed_roles": frozenset({"mep", "equipment", "valve"}),
                "restriction": "系统图仅接收竖向立管与设备",
                "reason": "系统图/原理图：仅竖向立管/设备，拒绝水平示意管段"}
    if code in ("generic_detail", "pc_dynamic", "pc_detail"):
        return {"kind": "non_model_sheet", "allowed_roles": frozenset(),
                "reason": f"图种 {code} 不参与主模型自动提取"}

    # 缺图种 code 时按图名/专业兜底
    if "平面图" in text or "布置图" in text:
        if disc == "结构":
            return {"kind": "struct_plan_layout", "allowed_roles": frozenset({"column", "beam", "beam_original", "slab", "wall"}),
                    "reason": "图名含平面图/布置图（结构兜底）"}
        if disc == "建筑":
            return {"kind": "arch_plan", "allowed_roles": frozenset({"wall", "door", "window", "opening", "stair"}),
                    "reason": "图名含平面图/布置图（建筑兜底）"}
        if disc in ("给排水", "电气", "暖通", "消防"):
            return {"kind": "mep_plan", "allowed_roles": frozenset({"mep", "equipment", "valve"}),
                    "reason": "图名含平面图/布置图（安装兜底）"}
    return {"kind": "unknown_or_non_model", "allowed_roles": frozenset(),
            "reason": f"未知图种或无主模型平面图特征（code={code or '空'}）"}


def _iter_text_entities(space: Any):
    """遍历 TEXT/MTEXT 以及块参照 INSERT 的属性 ATTRIB（很多结构图把柱号/轴号写在块属性里）。
    返回 (entity, effective_layer)。块属性优先用属性自身图层，空则沿用 INSERT 图层。
    """
    for ent in space.query("TEXT MTEXT"):
        yield ent, str(ent.dxf.get("layer", ""))
    try:
        inserts = space.query("INSERT")
    except Exception:
        inserts = []
    for ins in inserts:
        ins_layer = str(ins.dxf.get("layer", ""))
        for att in getattr(ins, "attribs", []) or []:
            try:
                if att.is_invisible:
                    continue
            except Exception:
                pass
            raw = str(att.dxf.get("text", "") or "").strip()
            if not raw:
                continue
            att_layer = str(att.dxf.get("layer", "") or "")
            if att_layer in {"", "0"}:
                att_layer = ins_layer  # 块属性常放在 0 层，按 CAD 惯例继承 INSERT 图层
            yield att, att_layer


def _collect_text_items(doc: Any) -> List[Dict[str, Any]]:
    """单遍读取 TEXT/MTEXT/INSERT-ATTRIB，返回归一化后的文本项（含原始坐标）。"""
    items: List[Dict[str, Any]] = []
    for ent, layer in _iter_text_entities(doc.modelspace()):
        try:
            raw = _text_value(ent)
        except Exception:
            raw = str(ent.dxf.get("text", "") or "").strip()
        if not raw:
            continue
        x, y = _text_pos(ent)
        items.append({"idx": len(items), "layer": layer, "raw": raw,
                      "txt": normalize_cad_text(raw), "x": x, "y": y,
                      "role": _layer_role(layer),
                      "source_entity": ent.dxftype()})
    return items


def cad_reading_profile(doc: Any) -> Dict[str, Any]:
    """CAD 图纸读取画像（用于报告展示“读到了什么”）：实体计数、图层、块与属性数量。
    只做只读统计，不改变模型；用于排查“文字在块属性里/图层为空”等真实图纸问题。
    """
    from collections import Counter
    msp = doc.modelspace()
    ent_counts = Counter()
    layers = set()
    block_names = Counter()
    attr_texts = 0
    for ent in msp:
        t = ent.dxftype()
        ent_counts[t] += 1
        ly = str(ent.dxf.get("layer", "") or "")
        if ly:
            layers.add(ly)
        if t == "INSERT":
            bn = str(ent.dxf.get("name", "") or "")
            if bn:
                block_names[bn] += 1
            for att in getattr(ent, "attribs", []) or []:
                if str(att.dxf.get("text", "") or "").strip():
                    attr_texts += 1
    return {
        "entities": dict(ent_counts.most_common()),
        "layers": sorted(layers),
        "inserts": sum(block_names.values()),
        "insert_attrib_texts": attr_texts,
        "top_blocks": dict(block_names.most_common(12)),
    }


def _grid_from_items(items: List[Dict[str, Any]]) -> Tuple[Dict[str, Tuple[float, float]], Optional[Tuple[float, float]]]:
    raw: Dict[str, Tuple[float, float]] = {}
    for it in items:
        L = it["layer"]
        if "轴网" not in L and "轴线" not in L:
            continue
        m = re.match(r"^([A-Za-z]+)(\d+)$", it["txt"])
        if m:
            raw[f"{m.group(1).upper()}{m.group(2)}"] = (it["x"], it["y"])
    if len(raw) < 2:
        return {}, None
    ox = min(p[0] for p in raw.values()); oy = min(p[1] for p in raw.values())
    return ({k: (round((p[0] - ox) / 1000.0, 3), round((p[1] - oy) / 1000.0, 3))
             for k, p in raw.items()}, (ox, oy))


def _floor_key_from_token(tok: str, elev: Optional[float] = None) -> Optional[str]:
    t = normalize_cad_text(tok).upper()
    if "基础" in t or t in {"BASE", "B0"}:
        return "BASE"
    if "屋面" in t or "屋顶" in t or t == "RF":
        return "RF"
    m = re.match(r"^F?(-?\d{1,2})F?$", t)
    if m:
        n = int(m.group(1))
        if n == 0:
            return "BASE" if (elev is not None and elev < 0) else None
        if 1 <= n <= 30:
            return str(n)
    return None


def parse_floor_table(sheet_docs: List[Tuple[Dict[str, Any], Any]], items_cache: Optional[Dict[int, List[Dict[str, Any]]]] = None) -> List[Dict[str, Any]]:
    """从结构层高表/楼层表识别层号、标高、层高（B 站 BIMMAKE「识别楼层表」同类做法）。
    支持整行文本（`2F 4.200 3.600`）和表格多单元行（同 y、x 递增的三个文字）。"""
    out: List[Dict[str, Any]] = []
    seen = set()
    for sh, doc in sheet_docs:
        cls = sh.get("classification") or {}
        title = str(cls.get("title") or "")
        items = (items_cache or {}).get(id(doc)) or _collect_text_items(doc)
        joined = " ".join(it["txt"] for it in items[:200])
        if not (any(k in (title + " " + joined) for k in ("楼层表", "层高表", "结构层高", "楼层标高"))
                or any("楼层" in it["layer"] or "层高" in it["layer"] for it in items)):
            continue
        # 1) 整行文本
        for it in items:
            m = RE_FLOOR_ROW.match(it["txt"])
            if not m:
                continue
            key = _floor_key_from_token(m.group(1), float(m.group(3)))
            if not key:
                continue
            elev = round(float(m.group(3)), 3); h = round(float(m.group(4)), 3)
            if h <= 0.5 or h > 30:
                continue
            if key not in seen:
                seen.add(key); out.append({"key": key, "elevation": elev, "height": h})
        if out:
            continue
        # 2) 表格多单元：按 y 行聚类，取「层号 + 标高 + 层高」三格
        rows: List[Dict[str, Any]] = []
        for it in sorted(items, key=lambda z: (-z["y"], z["x"])):
            row = next((r for r in rows if abs(r["y"] - it["y"]) <= 250.0), None)
            if row is None:
                row = {"y": it["y"], "cells": []}; rows.append(row)
            row["cells"].append(it)
        for row in rows:
            cells = sorted(row["cells"], key=lambda z: z["x"])
            for i in range(len(cells) - 2):
                a, b, c = cells[i]["txt"], cells[i + 1]["txt"], cells[i + 2]["txt"]
                if not (re.match(r"^-?(?:\d+(?:\.\d+)?)$", b) and re.match(r"^\d+(?:\.\d+)?$", c)):
                    continue
                key = _floor_key_from_token(a, float(b))
                if not key:
                    continue
                elev = round(float(b), 3); h = round(float(c), 3)
                if h <= 0.5 or h > 30:
                    continue
                if key not in seen:
                    seen.add(key); out.append({"key": key, "elevation": elev, "height": h})
                break
    return out


def floor_key_from_text(text: str) -> Optional[str]:
    """把“二层 / 2层 / 屋面层 / 基础层”归一为楼层键：'1'..'n' 或 'RF'。
    基础层/基础平面返回 'BASE'（作为独立基础层建模，符合 GTJ 基础构件放基础层的习惯）；无法判断返回 None。
    """
    t = str(text or "")
    if not t:
        return None
    if "屋面" in t or "屋顶" in t:
        return "RF"
    if "基础" in t:
        return "BASE"
    m = re.search(r"(?:第)?(\d{1,2})\s*层", t)
    if m and 1 <= int(m.group(1)) <= 30:
        return str(int(m.group(1)))
    m = re.search(r"(?:第)?([一二三四五六七八九十]+)层", t)
    if m:
        n = CN_NUM.get(m.group(1))
        if n:
            return str(n)
    return None


def build_storey_defs(sheet_docs: List[Tuple[Dict[str, Any], Any]], items_cache: Optional[Dict[int, List[Dict[str, Any]]]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Tuple[str, str, float, float]], bool]:
    """由分割图纸的 floor/title、墙标注高度动态推断楼层表；若图纸含楼层表/层高表则以其为准。"""
    keys: List[str] = []
    wall_heights: Dict[str, List[float]] = {}
    for sh, doc in sheet_docs:
        cls = sh.get("classification") or {}
        title = cls.get("title", "")
        key = floor_key_from_text(cls.get("floor", "")) or floor_key_from_text(title) or "1"
        keys.append(key)
        # v2.4：只有允许墙体构件的图种（建筑平面/墙柱平面等）才参与层高推断，避免内装/详图墙标注污染层高
        scope = _sheet_scope(cls)
        if "wall" not in scope["allowed_roles"]:
            continue
        for it in ((items_cache or {}).get(id(doc)) or _collect_text_items(doc)):
            if it["role"] not in ("wall", "wall_column", "multi"):
                continue
            m = RE_WALL.match(it["txt"]) or RE_WALL_NOANCHOR.match(it["txt"])
            if m:
                try:
                    hv = float(m.group(3))
                    if 1.5 <= hv <= 20:
                        wall_heights.setdefault(key, []).append(hv)
                except Exception:
                    pass
    nums = sorted({int(k) for k in keys if k.isdigit()}) or [1]
    max_n = max(nums)
    has_roof = "RF" in keys
    has_base = "BASE" in keys

    def _modal_h(key: str, default: float) -> float:
        vals = wall_heights.get(key) or []
        if not vals:
            return default
        return max(set(vals), key=lambda v: (vals.count(v), v))

    storeys: List[Dict[str, Any]] = []
    defs: Dict[str, Tuple[str, str, float, float]] = {}
    elev = 0.0
    if has_base:
        base_h = round(_modal_h("BASE", 1.8), 3)
        storeys.append({"id": "BASE", "name": "基础层", "elevation": round(-base_h, 3), "height": base_h,
                        "convention": "基础底面标高"})
        defs["BASE"] = ("BASE", "基础层", round(-base_h, 3), base_h)
    for n in range(1, max_n + 1):
        h = round(_modal_h(str(n), 3.6), 3)
        sid = f"F{n}"; name = CN_FLOOR_NAME.get(n, f"{n}层")
        storeys.append({"id": sid, "name": name, "elevation": round(elev, 3), "height": h})
        defs[sid] = (sid, name, round(elev, 3), h)
        elev += h
    if has_roof:
        h = round(_modal_h("RF", 3.0), 3)
        storeys.append({"id": "RF", "name": "屋面层", "elevation": round(elev, 3), "height": h})
        defs["RF"] = ("RF", "屋面层", round(elev, 3), h)

    # v2.3：优先采用图纸中的楼层表/层高表（层号、标高、层高），覆盖墙高推断值
    table = parse_floor_table(sheet_docs, items_cache)
    if table:
        by_id: Dict[str, Dict[str, Any]] = {s["id"]: dict(s) for s in storeys}
        for row in table:
            k = row["key"]
            if k == "BASE":
                sid, name = "BASE", "基础层"
            elif k == "RF":
                sid, name = "RF", "屋面层"
            else:
                n = int(k); sid, name = f"F{n}", CN_FLOOR_NAME.get(n, f"{n}层")
            entry: Dict[str, Any] = {"id": sid, "name": name,
                                     "elevation": round(row["elevation"], 3), "height": round(row["height"], 3)}
            if sid == "BASE":
                entry["convention"] = "基础底面标高"
            by_id[sid] = entry
        order = {"BASE": -1, "RF": 9999}
        ordered = sorted(by_id.values(), key=lambda x: (order.get(x["id"], int(x["id"][1:]) if x["id"].startswith("F") and x["id"][1:].isdigit() else 500)))
        storeys = ordered
        defs = {x["id"]: (x["id"], x["name"], round(x["elevation"], 3), round(x["height"], 3)) for x in ordered}
        has_roof = "RF" in defs
    return storeys, defs, has_roof

def _infer_storey_key(title: str, floor: str = "") -> str:
    return floor_key_from_text(floor) or floor_key_from_text(title) or "1"


def _parse_grid_from_sheet(msp) -> Dict[str, Tuple[float, float]]:
    pts: Dict[str, Tuple[float, float]] = {}
    for e, layer in _iter_text_entities(msp):
        if "轴网" not in layer and "轴线" not in layer:
            continue
        try:
            txt = _text_value(e)
        except Exception:
            txt = str(e.dxf.get("text", "") or "").strip()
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


def _storey_info(sid: str, defs: Optional[Dict[str, Tuple[str, str, float, float]]] = None):
    if defs and sid in defs:
        return defs[sid]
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


def _nearest_grid_point(pos, grid: Dict[str, Tuple[float, float]], tol: float = 1.6) -> Optional[str]:
    if pos is None or not grid:
        return None
    best = min(grid.items(), key=lambda kv: math.hypot(pos[0] - kv[1][0], pos[1] - kv[1][1]))
    d = math.hypot(pos[0] - best[1][0], pos[1] - best[1][1])
    return best[0] if d <= tol else None


def _grid_segments(grid: Dict[str, Tuple[float, float]]) -> List[Tuple[str, str, float, float, float, float]]:
    axes = _grid_axes(grid)
    xs = sorted(axes["x"].items(), key=lambda kv: kv[1])
    ys = sorted(axes["y"].items(), key=lambda kv: kv[1])
    segs = []
    for i in range(len(xs) - 1):
        for yl, _ in ys:
            a, b = xs[i][0] + yl, xs[i + 1][0] + yl
            if a in grid and b in grid:
                segs.append((a, b, grid[a][0], grid[a][1], grid[b][0], grid[b][1]))
    for j in range(len(ys) - 1):
        for xl, _ in xs:
            a, b = xl + ys[j][0], xl + ys[j + 1][0]
            if a in grid and b in grid:
                segs.append((a, b, grid[a][0], grid[a][1], grid[b][0], grid[b][1]))
    return segs


def _nearest_grid_segment(pos, grid: Dict[str, Tuple[float, float]], tol: float = 1.2) -> Optional[Tuple[str, str]]:
    if pos is None or not grid:
        return None
    best = None
    for a, b, x1, y1, x2, y2 in _grid_segments(grid):
        d = _point_to_seg_dist(pos[0], pos[1], x1, y1, x2, y2)
        if best is None or d < best[0]:
            best = (d, a, b)
    if best and best[0] <= tol:
        return best[1], best[2]
    return None


def _locate_bay(pos, grid: Dict[str, Tuple[float, float]], tol: float = 0.35) -> Optional[Tuple[str, str]]:
    if pos is None or not grid:
        return None
    axes = _grid_axes(grid)
    xs = sorted(axes["x"].items(), key=lambda kv: kv[1])
    ys = sorted(axes["y"].items(), key=lambda kv: kv[1])
    coord_key = {(round(v[0], 3), round(v[1], 3)): k for k, v in grid.items()}
    best = None
    for i in range(len(xs) - 1):
        x0, x1 = xs[i][1], xs[i + 1][1]
        for j in range(len(ys) - 1):
            y0, y1 = ys[j][1], ys[j + 1][1]
            inside = (x0 - tol <= pos[0] <= x1 + tol) and (y0 - tol <= pos[1] <= y1 + tol)
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            d = math.hypot(pos[0] - cx, pos[1] - cy)
            if inside:
                cand = (0.0, d, xs[i][0] + ys[j][0], xs[i + 1][0] + ys[j + 1][0])
            else:
                cand = (1.0, d, xs[i][0] + ys[j][0], xs[i + 1][0] + ys[j + 1][0])
            if (cand[0] == 0.0 or d <= 2.0) and (best is None or (cand[0], cand[1]) < (best[0], best[1])):
                best = cand
    if best and best[2] in grid and best[3] in grid:
        return best[2], best[3]
    return None


def _project_to_seg(px, py, x1, y1, x2, y2) -> Tuple[float, float, float]:
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return x1, y1, math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    qx, qy = x1 + t * dx, y1 + t * dy
    return qx, qy, math.hypot(px - qx, py - qy)


def _is_rebar_line(t: str) -> bool:
    if not t or "×" in t or "=" in t or "@" in t and re.search(r"@[A-Za-z]\d+", t):
        return False
    return bool(re.fullmatch(r"[0-9A-Za-z+()/,.;@\s]+", t) and REBAR_TOK.search(t))


def _parse_span(span_tok: Optional[str]) -> Tuple[Optional[int], int]:
    if not span_tok:
        return None, 0
    m = re.match(r"^(\d+)([AB]?)$", str(span_tok).upper())
    if not m:
        return None, 0
    return int(m.group(1)), (1 if m.group(2) == "A" else 2 if m.group(2) == "B" else 0)


def _parse_beam_fields(txt: str) -> Optional[Dict[str, Any]]:
    """解析梁标注：支持有 @A1-B2、无轴号、跨度带悬挑 KL1(2A)、多行合并后的文本。"""
    m = RE_BEAM.match(txt)
    if m:
        return {"name": m.group(1), "span": m.group(2), "w": int(m.group(3)), "h": int(m.group(4)),
                "rest": m.group(5), "ga": m.group(6).upper(), "gb": m.group(7).upper()}
    m = RE_BEAM_ANY.match(txt)
    if m:
        return {"name": m.group(1), "span": m.group(2), "w": int(m.group(3)), "h": int(m.group(4)),
                "rest": (m.group(5) or "").strip(), "ga": None, "gb": None}
    return None


def _mep_system(layer: str, name: str, title: str = "") -> str:
    """v2.7：委托 mep_rules 综合图层/编号前缀/图名判定主系统（新增热水/中水/采暖等）。"""
    sysname, _sub = mep_rules.classify_mep_system(layer, name, title)
    return sysname


def _mep_record_from_label(layer: str, name: str, spec: str, title: str, raw_text: str = "",
                           material_hint: Optional[str] = None,
                           connection_hint: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """v2.7：把安装管线/配管标注解析成统一字段（系统/子系统/管径/管材/连接方式/配管类型）。
    返回 {'kind','category','system','subsystem','top':{...},'geom':{...}}；无法识别返回 None。"""
    sysname, subsystem = mep_rules.classify_mep_system(layer, name, title)
    parsed = mep_rules.parse_diameter_spec(spec, sysname)
    if not parsed:
        return None
    if parsed.get("is_conduit"):
        cattrs = mep_rules.parse_conduit_attributes(spec, raw_text)
        if not cattrs:
            return None
        return {
            "kind": "conduit", "category": "电气配管", "system": sysname, "subsystem": subsystem,
            "top": {"conduit_type": cattrs["conduit_type"], "material": cattrs["material"],
                    "material_cn": cattrs["material_cn"], "material_group": cattrs["material_group"],
                    "connection": cattrs["connection"], "spec_raw": cattrs.get("spec_raw", "")},
            "geom": {"diameter_mm": cattrs["diameter_mm"], "diameter_label": cattrs["diameter_label"],
                     "diameter_system": "配管", "dn_mm": cattrs["dn_mm"],
                     "outer_diameter_mm": cattrs["outer_diameter_mm"],
                     "conduit_type": cattrs["conduit_type"], "wires": cattrs["wires"],
                     "wire_spec": cattrs.get("wire_spec", "")},
        }
    attrs = mep_rules.resolve_pipe_attributes(sysname, subsystem, spec, layer, name,
                                              material_hint=material_hint, connection_hint=connection_hint)
    if not attrs:
        return None
    return {
        "kind": "pipe", "category": mep_rules.category_for_pipe(sysname, subsystem),
        "system": sysname, "subsystem": subsystem,
        "top": {"pipe_type": attrs["pipe_type"], "pipe_type_key": attrs["pipe_type_key"],
                "material": attrs["material"], "material_cn": attrs["material_cn"],
                "material_group": attrs["material_group"], "connection": attrs["connection"],
                "connection_basis": attrs["connection_basis"], "diameter_source": attrs["diameter_source"],
                "spec_raw": attrs["spec_raw"]},
        "geom": {"diameter_mm": attrs["diameter_mm"], "diameter_label": attrs["diameter_label"],
                 "diameter_system": attrs["diameter_system"], "dn_mm": attrs["dn_mm"],
                 "outer_diameter_mm": attrs["outer_diameter_mm"],
                 "wall_thickness_mm": attrs["wall_thickness_mm"]},
    }


def extract_from_segment_dir(seg_dir: str) -> Dict[str, Any]:
    seg = Path(seg_dir)
    result = json.loads((seg / "result.json").read_text(encoding="utf-8"))
    sheets = result.get("sheets", [])
    sheet_docs: List[Tuple[Dict[str, Any], Any]] = []
    for sh in sheets:
        fp = seg / (sh.get("export_file") or "")
        if fp.exists():
            sheet_docs.append((sh, ezdxf.readfile(str(fp))))

    # v2.3：单遍采集并归一化全部文字（全角/钢筋符号/乘号/空格），供网格、楼层表与构件识别复用
    items_cache: Dict[int, List[Dict[str, Any]]] = {}
    normalized_changed = 0
    role_counts: Dict[str, int] = {}
    ignored_layer_texts = 0
    reading_profile: Dict[str, Any] = {"sheets": len(sheet_docs), "entity_totals": {}, "layers": [],
                                       "inserts": 0, "insert_attrib_texts": 0, "blocks_sample": {}}
    for sh, doc in sheet_docs:
        its = _collect_text_items(doc)
        items_cache[id(doc)] = its
        prof = cad_reading_profile(doc)
        for ek, ev in prof["entities"].items():
            reading_profile["entity_totals"][ek] = reading_profile["entity_totals"].get(ek, 0) + ev
        reading_profile["layers"] = sorted(set(reading_profile["layers"]) | set(prof["layers"]))
        reading_profile["inserts"] += prof["inserts"]
        reading_profile["insert_attrib_texts"] += prof["insert_attrib_texts"]
        for bk, bv in prof["top_blocks"].items():
            reading_profile["blocks_sample"][bk] = reading_profile["blocks_sample"].get(bk, 0) + bv
        reading_profile["blocks_sample"] = dict(sorted(reading_profile["blocks_sample"].items(), key=lambda kv: -kv[1])[:16])
        for it in its:
            if it["txt"] != it["raw"]:
                normalized_changed += 1
            if it["role"] == "ignore":
                ignored_layer_texts += 1
            elif it["role"]:
                role_counts[it["role"]] = role_counts.get(it["role"], 0) + 1

    # 1) 全局网格：取第一张含 >=2 个轴网交点的图纸
    grid: Dict[str, Tuple[float, float]] = {}
    for sh, doc in sheet_docs:
        g, _origin = _grid_from_items(items_cache[id(doc)])
        if len(g) >= 2:
            grid = g
            break
    if not grid:
        raise ValueError("未能在分割图纸中找到轴网交点标注（图层含“轴网/轴线”的 A1/B2 形式文字）")
    axes = _grid_axes(grid)

    # 2) 动态楼层表：标题/墙高推断；若图纸含楼层表/层高表则以其为准
    storeys, storey_defs, has_roof = build_storey_defs(sheet_docs, items_cache)
    # v2.8：全局扫描结构设计说明/楼层混凝土强度等级表（设计说明图层即使不参与构件提取，文本仍进入 items_cache）
    _all_note_texts: List[str] = []
    for _sh, _doc in sheet_docs:
        for _it in items_cache.get(id(_doc), []):
            _t = _it.get("txt", "")
            if _t:
                _all_note_texts.append(_t)
    civil_notes = civil_rules.parse_concrete_notes(_all_note_texts, storeys)
    civil_notes["cover_rules"] = civil_rules.parse_cover_notes(_all_note_texts)
    floor_table = parse_floor_table(sheet_docs, items_cache)
    max_floor = max([int(k[1:]) for k in storey_defs if k.startswith("F") and k[1:].isdigit()] or [1])

    elements: List[Dict[str, Any]] = []
    counters: Dict[str, int] = {}
    unmatched: List[Dict[str, str]] = []
    parsed = 0
    seen = set()
    scope_stats: Dict[str, Any] = {
        "policy": "v2.4-sheet-scope",
        "sheets_by_kind": {},
        "skipped_sheets": [],
        "restricted_sheets": [],
        "rejected_labels": 0,
        "rejected_by_scope": {},
        "rejected_by_role": {},
        "rejected_samples": [],
        "text_inferred_roles": 0,
        "ambiguous_layer_texts": 0,
        "ignored_layer_texts": ignored_layer_texts,
    }
    rec: Dict[str, Any] = {
        "normalized_texts": normalized_changed,
        "layer_roles": dict(sorted(role_counts.items())),
        "reading_profile": reading_profile,
        "methods": {},
        "confidence_buckets": {"high>=0.9": 0, "medium0.8-0.9": 0, "low<0.8": 0},
        "multiline_clusters": 0,
        "inferred_positions": 0,
        "original_annotations": 0,
        "floor_table_rows": len(floor_table),
        "low_confidence_count": 0,
        "low_confidence_sample": [],
        "sheet_scope": scope_stats,
    }
    low_conf: List[Dict[str, Any]] = []
    # v2.7：安装专业立管/管材/连接方式统计与暂存
    riser_markers: List[Dict[str, Any]] = []
    riser_sys_pending: List[Dict[str, Any]] = []
    axis_risers: Dict[str, Dict[str, Any]] = {}
    mep_stats: Dict[str, Any] = {
        "plan_markers": 0, "system_risers": 0, "risers": 0, "merged": 0,
        "plan_only": 0, "system_only": 0, "pipe_types": {}, "connections": {},
        "diameter_formats": {}, "warnings": [],
    }
    rec["mep"] = mep_stats

    def add(el: Dict[str, Any], method: str = "anchor") -> Optional[Dict[str, Any]]:
        nonlocal parsed
        key = (el["storey"], el["kind"], el.get("name"), json.dumps(el["geometry"], sort_keys=True, ensure_ascii=False))
        if key in seen:
            return None
        seen.add(key)
        prefix = {"column": "COL", "footing": "FDN", "pile": "PILE", "pile_cap": "CAP", "beam": "BEAM",
                  "slab": "SLAB", "wall": "WALL", "door": "DOOR", "window": "WIN", "stair": "STAIR",
                  "pipe": "PIPE", "duct": "DUCT", "cable_tray": "TRAY", "conduit": "COND",
                  "equipment": "EQ", "valve": "VALVE"}.get(el["kind"], "EL")
        k = f"{el['storey']}-{prefix}"
        counters[k] = counters.get(k, 0) + 1
        el["id"] = f"{k}-{counters[k]:02d}"
        el["recognition_method"] = method
        conf = float(el.get("confidence", 0.9))
        if conf >= 0.9:
            rec["confidence_buckets"]["high>=0.9"] += 1
        elif conf >= 0.8:
            rec["confidence_buckets"]["medium0.8-0.9"] += 1
        else:
            rec["confidence_buckets"]["low<0.8"] += 1
        if conf < 0.85:
            low_conf.append({"id": el["id"], "category": el["category"], "storey": el["storey"],
                             "name": el.get("name"), "confidence": conf, "method": method,
                             "sheet": el.get("source", {}).get("drawing_no")})
        rec["methods"][method] = rec["methods"].get(method, 0) + 1
        if method not in ("anchor", "direct"):
            rec["inferred_positions"] += 1
        elements.append(el)
        parsed += 1
        return el

    for sh, doc in sheet_docs:
        cls = sh.get("classification") or {}
        title = cls.get("title", "")
        no = cls.get("drawing_no") or sh.get("sheet_no", "")
        items = items_cache[id(doc)]
        scope = _sheet_scope(cls)
        scope_kind = scope["kind"]
        allowed_roles = scope["allowed_roles"]
        scope_stats["sheets_by_kind"][scope_kind] = scope_stats["sheets_by_kind"].get(scope_kind, 0) + 1
        if not allowed_roles:
            scope_stats["skipped_sheets"].append({
                "sheet": sh.get("sheet_id"), "drawing_no": no, "title": title,
                "scope": scope_kind, "reason": scope["reason"],
            })
        elif scope.get("restriction"):
            scope_stats["restricted_sheets"].append({
                "sheet": sh.get("sheet_id"), "drawing_no": no, "title": title,
                "scope": scope_kind, "restriction": scope["restriction"],
            })

        # v2.4：解析本图每条文字的有效角色（空/0 图层、墙柱/梁板混层按文字语法回退），再按图种门控拦截
        sheet_roles: Dict[int, Optional[str]] = {}
        for it in items:
            raw = it["role"]
            if raw in ("ignore", "grid"):
                sheet_roles[it["idx"]] = raw
                continue
            eff = raw
            if raw in (None, "wall_column", "beam_slab", "multi"):
                tr = _role_from_text(it["txt"])
                if tr:
                    eff = tr
                    scope_stats["text_inferred_roles"] += 1
                    if raw in ("wall_column", "beam_slab", "multi"):
                        scope_stats["ambiguous_layer_texts"] += 1
            elif scope_kind in ("struct_wall_column_plan", "struct_beam_slab_plan",
                                "struct_plan_layout") and raw in allowed_roles:
                tr = _role_from_text(it["txt"])
                if tr and tr in allowed_roles and tr != raw:
                    eff = tr
                    scope_stats["text_inferred_roles"] += 1
            if eff in (None, "grid", "ignore"):
                sheet_roles[it["idx"]] = eff
                continue
            if eff not in allowed_roles:
                scope_stats["rejected_labels"] += 1
                scope_stats["rejected_by_scope"][scope_kind] = scope_stats["rejected_by_scope"].get(scope_kind, 0) + 1
                scope_stats["rejected_by_role"][eff] = scope_stats["rejected_by_role"].get(eff, 0) + 1
                if len(scope_stats["rejected_samples"]) < 40:
                    scope_stats["rejected_samples"].append({
                        "sheet": no, "title": title, "scope": scope_kind, "layer": it["layer"],
                        "role": eff, "text": it["txt"][:90],
                    })
                sheet_roles[it["idx"]] = None
                continue
            sheet_roles[it["idx"]] = eff

        sheet_grid, grid_origin = _grid_from_items(items)
        if len(sheet_grid) < 2:
            sheet_grid, grid_origin = grid, None
        skey = _infer_storey_key(title, cls.get("floor", ""))
        sid_candidate = skey if skey in {"BASE", "RF"} else f"F{int(skey)}"
        storey = sid_candidate if sid_candidate in storey_defs else "F1"
        _, sname, elev, height = _storey_info(storey, storey_defs)
        top_z = elev + height
        walls_here = [e for e in elements if e["kind"] == "wall" and e["storey"] == storey]
        sheet_beams: List[Dict[str, Any]] = []
        consumed: set = set()
        sheet_originals: List[Dict[str, Any]] = []

        def pos_of(it: Dict[str, Any]) -> Optional[Tuple[float, float]]:
            if grid_origin is None:
                return None
            return ((it["x"] - grid_origin[0]) / 1000.0, (it["y"] - grid_origin[1]) / 1000.0)

        def mk_src(layer: str) -> Dict[str, Any]:
            return {"sheet": sh.get("sheet_id"), "title": title, "drawing_no": no, "layer": layer}

        def emit_beam(f: Dict[str, Any], layer: str, method: str, conf: float,
                      extra_source: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
            name, w, h, rest = f["name"], f["w"], f["h"], (f.get("rest") or "")
            ga, gb = f.get("ga"), f.get("gb")
            if not ga or not gb or ga not in sheet_grid or gb not in sheet_grid:
                return None
            x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
            clean_rest, cg_beam, cdur_beam = civil_rules.strip_concrete_tokens(rest)
            rb = _parse_rebar_tokens(clean_rest.upper())
            up = name.upper()
            is_fdn = ("基础梁" in layer) or layer == "foundation_beam" or "基础梁" in title
            if is_fdn or up.startswith(("JCL", "JC")):
                cat = "基础梁"
            elif up.startswith("WKL"):
                cat = "屋面框架梁"
            elif up.startswith("KL"):
                cat = "框架梁"
            elif up.startswith("LL"):
                cat = "连梁"
            elif up.startswith("QL"):
                cat = "圈梁"
            elif up.startswith("GL"):
                cat = "过梁"
            else:
                cat = "非框架梁"
            z1 = (elev + height) if (cat == "基础梁" and storey == "BASE") else (elev if cat == "基础梁" else top_z)
            src = mk_src(layer)
            if extra_source:
                src.update(extra_source)
            el: Dict[str, Any] = {
                "kind": "beam", "category": cat, "discipline": "structure", "storey": storey, "name": name,
                "geometry": {"x1": x1, "y1": y1, "z1": z1, "x2": x2, "y2": y2, "z2": z1,
                             "width": w / 1000.0, "height": h / 1000.0},
                "rebar": {"top": rb.get("top", ""), "bottom": rb.get("bottom", ""),
                          "stirrup": rb.get("stirrup", ""), "side": rb.get("side", "")},
                "concrete_grade": cg_beam, "concrete_durability": cdur_beam,
                "concrete_explicit": bool(cg_beam), "source": src, "confidence": conf,
            }
            span_count, cantilever = _parse_span(f.get("span"))
            if span_count is not None:
                el["span_count"] = span_count
                el["cantilever"] = cantilever
            added = add(el, method)
            if added is not None:
                sheet_beams.append(added)
            return added

        # ---------- 1) 多行平法集中标注聚类（B 站 GTJ 梁“提取集中标注/原位标注”做法） ----------
        headers = [it for it in items
                   if sheet_roles.get(it["idx"]) in ("beam", "foundation_beam") and RE_BEAM_HEAD.match(it["txt"])]
        for hdr in headers:
            if hdr["idx"] in consumed:
                continue
            hp = pos_of(hdr)
            if hp is None:
                continue
            cands = []
            for it in items:
                if it["idx"] in consumed or it["idx"] == hdr["idx"]:
                    continue
                if sheet_roles.get(it["idx"]) not in ("beam", "foundation_beam") or not _is_rebar_line(it["txt"]):
                    continue
                p2 = pos_of(it)
                if p2 is None:
                    continue
                d = math.hypot(p2[0] - hp[0], p2[1] - hp[1])
                if d <= 1.5:
                    cands.append((d, it))
            if not cands:
                continue
            cands.sort(key=lambda z: z[0])
            parts = [it for _, it in cands[:4]]
            combined = hdr["txt"] + " " + " ".join(p["txt"] for p in parts)
            f = _parse_beam_fields(combined)
            if not f:
                continue
            if not f.get("ga"):
                seg = _nearest_grid_segment(hp, sheet_grid, 1.2)
                if not seg:
                    for c in [hdr] + parts:
                        consumed.add(c["idx"])
                    unmatched.append({"sheet": no, "layer": hdr["layer"], "text": combined,
                                      "reason": "多行集中标注未找到邻近轴线/梁段"})
                    continue
                f["ga"], f["gb"] = seg
            consumed.update([hdr["idx"]] + [p["idx"] for p in parts])
            rec["multiline_clusters"] += 1
            emit_beam(f, hdr["layer"], "multiline_concentrated", 0.9,
                      {"annotation_mode": "multi_line_concentrated", "matched_lines": len(parts) + 1})

        # ---------- 2) 逐条标注解析（优先 @轴号，缺失时按坐标就近推断） ----------
        for it in items:
            if it["idx"] in consumed:
                continue
            layer = it["layer"]
            role = sheet_roles.get(it["idx"])
            txt = it["txt"]
            if not txt or role in (None, "grid"):
                continue
            if role == "beam_original":
                sheet_originals.append(it)
                continue
            src = mk_src(layer)
            pos = pos_of(it)
            try:
                if role == "column":
                    m = RE_COL.match(txt)
                    method, conf = "anchor", 0.95
                    if m:
                        name, w, d, rest, gname = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4), m.group(5).upper()
                        if gname not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gname]
                    else:
                        m2 = RE_COL_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, w, d, rest = m2.group(1), int(m2.group(2)), int(m2.group(3)), m2.group(4)
                        gp = _nearest_grid_point(pos, sheet_grid)
                        if not gp:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到邻近轴网交点"}); continue
                        x, y = sheet_grid[gp]; method, conf = "inferred_grid_point", 0.82
                    clean_rest, cg_col, cdur_col = civil_rules.strip_concrete_tokens(rest)
                    rb = civil_rules.parse_column_rebar(clean_rest)
                    up = name.upper()
                    if up.startswith("GZ"):
                        cat = "构造柱"
                    elif up.startswith(("AZ", "AZZ", "GHJ", "YBZ", "GBZ")):
                        cat = "暗柱"
                    elif up.startswith("DZ"):
                        cat = "端柱"
                    else:
                        cat = "框架柱"
                    col_el = {"kind": "column", "category": cat, "discipline": "structure", "storey": storey, "name": name,
                              "geometry": {"x": x, "y": y, "z": elev, "width": w / 1000.0, "depth": d / 1000.0, "height": height},
                              "rebar": rb,
                              "concrete_grade": cg_col, "concrete_durability": cdur_col,
                              "concrete_explicit": bool(cg_col), "source": src, "confidence": conf}
                    if cat in ("暗柱", "端柱"):
                        wmt = civil_rules.parse_wall_edge_member_type(name)
                        if wmt:
                            col_el["wall_member_type"] = wmt
                    add(col_el, method)

                elif role == "footing":
                    handled = False
                    mp = RE_PILE.match(txt)
                    method, conf = "anchor", 0.95
                    if not mp:
                        mp2 = RE_PILE_NOANCHOR.match(txt)
                        if mp2:
                            gp = _nearest_grid_point(pos, sheet_grid)
                            if gp:
                                name, dia, L = mp2.group(1), int(mp2.group(2)), int(mp2.group(3))
                                x, y = sheet_grid[gp]; method, conf = "inferred_grid_point", 0.82
                                add({"kind": "pile", "category": "桩", "discipline": "structure", "storey": storey, "name": name,
                                     "geometry": {"x": x, "y": y, "z": round(elev - L / 1000.0, 3), "width": dia / 1000.0,
                                                  "depth": dia / 1000.0, "height": L / 1000.0, "diameter": dia / 1000.0},
                                     "concrete_grade": "", "fallback_concrete_grade": "C35", "source": src, "confidence": conf}, method)
                                handled = True
                    elif mp:
                        name, dia, L, gname = mp.group(1), int(mp.group(2)), int(mp.group(3)), mp.group(4).upper()
                        if gname in sheet_grid:
                            x, y = sheet_grid[gname]
                            add({"kind": "pile", "category": "桩", "discipline": "structure", "storey": storey, "name": name,
                                 "geometry": {"x": x, "y": y, "z": round(elev - L / 1000.0, 3), "width": dia / 1000.0,
                                              "depth": dia / 1000.0, "height": L / 1000.0, "diameter": dia / 1000.0},
                                 "concrete_grade": "", "fallback_concrete_grade": "C35", "source": src, "confidence": conf}, method)
                        else:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt})
                        handled = True
                    if handled:
                        continue
                    m = RE_FOOT.match(txt)
                    method, conf = "anchor", 0.94
                    if m:
                        name, w, d, h, rest, gname = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), (m.group(5) or ""), m.group(6).upper()
                        if gname not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gname]
                    else:
                        m2 = RE_FOOT_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, w, d, h, rest = m2.group(1), int(m2.group(2)), int(m2.group(3)), int(m2.group(4)), (m2.group(5) or "")
                        gp = _nearest_grid_point(pos, sheet_grid)
                        if not gp:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到邻近轴网交点"}); continue
                        x, y = sheet_grid[gp]; method, conf = "inferred_grid_point", 0.82
                    up = name.upper()
                    if up.startswith("CT"):
                        cat = "承台"
                    elif up.startswith(("TJ", "TJB")):
                        cat = "条形基础"
                    elif up.startswith(("FB", "FBP")):
                        cat = "筏板基础"
                    else:
                        cat = "独立基础"
                    kind = "pile_cap" if cat == "承台" else "footing"
                    clean_rest, cg_foot, cdur_foot = civil_rules.strip_concrete_tokens(rest)
                    rebar = {"bottom": clean_rest.strip().upper()} if clean_rest.strip() else {}
                    fz = elev if storey == "BASE" else round(elev - h / 1000.0, 3)
                    add({"kind": kind, "category": cat, "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": fz, "width": w / 1000.0, "depth": d / 1000.0, "height": h / 1000.0},
                         "rebar": rebar, "concrete_grade": cg_foot, "concrete_durability": cdur_foot,
                         "concrete_explicit": bool(cg_foot), "source": src, "confidence": conf}, method)

                elif role in ("beam", "foundation_beam"):
                    f = _parse_beam_fields(txt)
                    if not f:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    method, conf = "anchor", 0.93
                    if not (f.get("ga") and f.get("gb") and f["ga"] in sheet_grid and f["gb"] in sheet_grid):
                        if f.get("ga") or f.get("gb"):
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        seg = _nearest_grid_segment(pos, sheet_grid, 1.2)
                        if not seg:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到邻近轴线梁段"}); continue
                        f["ga"], f["gb"] = seg
                        method = "inferred_span"
                        conf = 0.84 if (f.get("rest") or "").strip() else 0.74
                    lrole = "foundation_beam" if role == "foundation_beam" else "beam"
                    added = emit_beam(f, lrole if role == "foundation_beam" else layer, method, conf)
                    if added is None:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt})

                elif role == "slab":
                    m = RE_SLAB.match(txt)
                    method, conf = "anchor", 0.93
                    if m:
                        name, h, rest, ga, gb = m.group(1), int(m.group(2)), m.group(3), m.group(4).upper(), m.group(5).upper()
                        if ga not in sheet_grid or gb not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    else:
                        m2 = RE_SLAB_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, h, rest = m2.group(1), int(m2.group(2)), (m2.group(3) or "")
                        bay = _locate_bay(pos, sheet_grid)
                        if not bay:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到所在柱网格区"}); continue
                        ga, gb = bay; method, conf = "inferred_bay", 0.82
                    x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    x0, y0 = min(x1, x2), min(y1, y2); w, d = abs(x2 - x1), abs(y2 - y1)
                    cat = "悬挑板" if name.upper().startswith("XB") else "现浇板"
                    clean_rest, cg_slab, cdur_slab = civil_rules.strip_concrete_tokens(rest)
                    add({"kind": "slab", "category": cat, "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x0, "y": y0, "z": top_z, "width": w, "depth": d, "thickness": h / 1000.0},
                         "rebar": _slab_rebar(clean_rest.upper()), "concrete_grade": cg_slab,
                         "concrete_durability": cdur_slab, "concrete_explicit": bool(cg_slab),
                         "source": src, "confidence": conf}, method)

                elif role == "wall":
                    m = RE_WALL.match(txt)
                    method, conf = "anchor", 0.9
                    if m:
                        name, t, H, rest, ga, gb = m.group(1), int(m.group(2)), float(m.group(3)), m.group(4) or "", m.group(5).upper(), m.group(6).upper()
                        if ga not in sheet_grid or gb not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                    else:
                        m2 = RE_WALL_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, t, H, rest = m2.group(1), int(m2.group(2)), float(m2.group(3)), m2.group(4) or ""
                        seg = _nearest_grid_segment(pos, sheet_grid, 1.2)
                        if not seg:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到邻近轴线墙段"}); continue
                        ga, gb = seg; method, conf = "inferred_span", 0.8
                    x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    up = name.upper()
                    cat = "剪力墙" if up.startswith(("Q", "JLQ", "QZ")) and not up.startswith(("QL", "QZ")) else ("剪力墙" if up.startswith(("JLQ", "QZ")) or re.match(r"^Q\d", up) else "砌体墙")
                    clean_rest, cg_wall, cdur_wall = civil_rules.strip_concrete_tokens(rest)
                    rb: Dict[str, Any] = civil_rules.parse_wall_rebar(clean_rest) if cat == "剪力墙" else {}
                    if rb and not rb.get("faces"):
                        rb["faces"] = 2
                    el = {"kind": "wall", "category": cat, "discipline": "structure" if cat == "剪力墙" else "architecture",
                          "storey": storey, "name": name,
                          "geometry": {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "z1": elev, "z2": elev, "thickness": t / 1000.0, "height": H, "bottom_z": elev},
                          "rebar": rb, "concrete_grade": cg_wall if cat == "剪力墙" else "",
                          "concrete_durability": cdur_wall if cat == "剪力墙" else "",
                          "concrete_explicit": bool(cg_wall) if cat == "剪力墙" else False,
                          "source": src, "confidence": conf}
                    if cat == "砌体墙":
                        el["material"] = "masonry"
                    add(el, method)
                    walls_here = [e for e in elements if e["kind"] == "wall" and e["storey"] == storey]

                elif role in ("door", "window", "opening"):
                    m = RE_OPEN.match(txt)
                    method, conf = "anchor", 0.9
                    host = None
                    if m:
                        name, w, h, ga, gb = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4).upper(), (m.group(5) or "").upper()
                        if ga not in sheet_grid or (gb and gb not in sheet_grid):
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        if gb:
                            ax, ay = sheet_grid[ga]; bx, by = sheet_grid[gb]
                            cx, cy = (ax + bx) / 2.0, (ay + by) / 2.0
                            angle = math.degrees(math.atan2(by - ay, bx - ax))
                        else:
                            cx, cy = sheet_grid[ga]; angle = 0.0
                        for wall in walls_here:
                            wg = wall["geometry"]
                            if gb:
                                e1 = (round(wg["x1"], 2), round(wg["y1"], 2)); e2 = (round(wg["x2"], 2), round(wg["y2"], 2))
                                if {e1, e2} == {(round(sheet_grid[ga][0], 2), round(sheet_grid[ga][1], 2)), (round(sheet_grid[gb][0], 2), round(sheet_grid[gb][1], 2))}:
                                    host = wall; break
                            elif _point_to_seg_dist(cx, cy, wg["x1"], wg["y1"], wg["x2"], wg["y2"]) < 0.25:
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
                    else:
                        m2 = RE_OPEN_NOANCHOR.match(txt)
                        if not m2 or pos is None:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, w, h = m2.group(1), int(m2.group(2)), int(m2.group(3))
                        best = None
                        for wall in walls_here:
                            wg = wall["geometry"]
                            qx, qy, dist = _project_to_seg(pos[0], pos[1], wg["x1"], wg["y1"], wg["x2"], wg["y2"])
                            if best is None or dist < best[0]:
                                best = (dist, wall, qx, qy)
                        if best and best[0] <= 0.8:
                            _, host, cx, cy = best
                            angle = math.degrees(math.atan2(host["geometry"]["y2"] - host["geometry"]["y1"], host["geometry"]["x2"] - host["geometry"]["x1"]))
                            method, conf = "inferred_wall", 0.78
                        else:
                            seg = _nearest_grid_segment(pos, sheet_grid, 1.2)
                            if not seg:
                                unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到宿主墙或邻近轴线"}); continue
                            ga, gb = seg; ax, ay = sheet_grid[ga]; bx, by = sheet_grid[gb]
                            cx, cy = (ax + bx) / 2.0, (ay + by) / 2.0
                            angle = math.degrees(math.atan2(by - ay, bx - ax))
                            method, conf = "inferred_span", 0.66
                    if host:
                        wg = host["geometry"]
                        angle = math.degrees(math.atan2(wg["y2"] - wg["y1"], wg["x2"] - wg["x1"]))
                    if role == "door":
                        kind = "door"
                    elif role == "window":
                        kind = "window"
                    else:
                        nm_up = name.upper()
                        if nm_up.startswith(("M", "FM", "TLM")):
                            kind = "door"
                        elif nm_up.startswith(("C", "FC", "LC", "GC")):
                            kind = "window"
                        else:
                            kind = "door" if "门" in layer else "window"
                    z = elev + (0.9 if kind == "window" else 0.0)
                    add({"kind": kind, "category": "门" if kind == "door" else "窗", "discipline": "architecture", "storey": storey, "name": name,
                         "geometry": {"x": cx, "y": cy, "z": z, "width": w / 1000.0, "height": h / 1000.0, "angle_deg": angle,
                                      "host_id": host["id"] if host else None},
                         "source": src, "confidence": (conf if host else min(conf, 0.7))}, method)

                elif role == "stair":
                    m = RE_STAIR.match(txt)
                    method, conf = "anchor", 0.9
                    if m:
                        name, w, d, t, gname = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5).upper()
                        if gname not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gname]
                    else:
                        m2 = RE_STAIR_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, w, d, t = m2.group(1), int(m2.group(2)), int(m2.group(3)), int(m2.group(4))
                        gp = _nearest_grid_point(pos, sheet_grid)
                        if not gp:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gp]; method, conf = "inferred_grid_point", 0.8
                    add({"kind": "stair", "category": "楼梯", "discipline": "structure", "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": elev, "width": w / 1000.0, "depth": d / 1000.0, "thickness": t / 1000.0},
                         "rebar": {"bottom_x": "C10@150", "bottom_y": "C10@150"}, "concrete_grade": "",
                         "concrete_explicit": False, "source": src, "confidence": conf}, method)

                elif role == "equipment":
                    m = RE_EQUIP.match(txt)
                    method, conf = "anchor", 0.92
                    if m:
                        name, label, w, d, h, gname, ztxt = m.group(1), m.group(2), int(m.group(3)), int(m.group(4)), int(m.group(5)), m.group(6).upper(), m.group(7)
                        if gname not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gname]
                    else:
                        m2 = RE_EQUIP_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, label, w, d, h, ztxt = m2.group(1), m2.group(2), int(m2.group(3)), int(m2.group(4)), int(m2.group(5)), m2.group(6)
                        gp = _nearest_grid_point(pos, sheet_grid)
                        if not gp:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到邻近轴网交点"}); continue
                        x, y = sheet_grid[gp]; method, conf = "inferred_grid_point", 0.8
                    z = float(ztxt) if ztxt is not None else elev
                    if "配电箱" in label: cat = "配电箱"
                    elif "弱电" in label or name.upper().startswith("RD"): cat = "弱电设备"
                    elif "消防控制" in label or "火灾报警" in label or name.upper().startswith("FAS"): cat = "消防电设备"
                    elif "排烟" in label or "消防" in label: cat = "消防设备"
                    elif "泵" in label: cat = "给水设备"
                    elif "空调" in label or "机组" in label or "新风" in label: cat = "暖通设备"
                    else: cat = "其他"
                    sysmap = {"给水设备": "给水", "消防设备": "消防", "消防电设备": "火灾报警", "配电箱": "强电",
                              "弱电设备": "弱电", "暖通设备": "空调", "其他": "其他"}
                    add({"kind": "equipment", "category": cat, "discipline": "mep", "system": sysmap[cat], "storey": storey, "name": name,
                         "tags": [label],
                         "geometry": {"x": x, "y": y, "z": z, "width": w / 1000.0, "depth": d / 1000.0, "height": h / 1000.0},
                         "source": src, "confidence": conf}, method)

                elif role == "valve":
                    m = RE_VALVE.match(txt)
                    method, conf = "anchor", 0.9
                    if m:
                        name, dn, gname, ztxt = m.group(1), int(m.group(2)), m.group(3).upper(), m.group(4)
                        if gname not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gname]
                    else:
                        m2 = RE_VALVE_NOANCHOR.match(txt)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, dn, ztxt = m2.group(1), int(m2.group(2)), m2.group(3)
                        gp = _nearest_grid_point(pos, sheet_grid)
                        if not gp:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x, y = sheet_grid[gp]; method, conf = "inferred_grid_point", 0.8
                    vsys, vsub = mep_rules.classify_mep_system(layer, name, title)
                    # 阀门编号 ZJF 等无系统线索时按给水阀门处理（v2.7 后续再按最近管道继承）
                    if vsys == "强电" and "电" not in layer and "阀" in layer + txt:
                        vsys, vsub = "给水", ""
                    add({"kind": "valve", "category": "阀门", "discipline": "mep", "system": vsys, "subsystem": vsub,
                         "storey": storey, "name": name,
                         "geometry": {"x": x, "y": y, "z": float(ztxt) if ztxt else elev + 1.0,
                                      "width": 0.3, "depth": 0.3, "height": 0.5, "diameter_mm": dn,
                                      "dn_mm": dn, "diameter_label": f"DN{dn}"},
                         "source": src, "confidence": conf}, method)

                elif role == "mep":
                    # v2.7①：平面图立管标记（编号 + 管径/材质 + 立管 + @轴号）先解析
                    if scope_kind != "mep_system":
                        marker = mep_rules.parse_riser_plan_marker(txt)
                        if marker:
                            mrec = _mep_record_from_label(layer, marker["name"], marker["spec"], title, txt,
                                                          marker.get("material_hint"), marker.get("connection_hint"))
                            if not mrec or mrec["kind"] not in ("pipe", "conduit"):
                                unmatched.append({"sheet": no, "layer": layer, "text": txt,
                                                  "reason": "平面立管标注无法解析管径/配管规格"}); continue
                            gp = (marker.get("grid") or "").upper()
                            if gp in sheet_grid:
                                x, y = sheet_grid[gp]; method, conf = "riser_plan_anchor", 0.95
                            else:
                                gp2 = _nearest_grid_point(pos, sheet_grid)
                                if gp2:
                                    gp, (x, y) = gp2, sheet_grid[gp2]; method, conf = "riser_plan_grid_inferred", 0.86
                                else:
                                    x, y = pos_of(it) or (0.0, 0.0); method, conf = "riser_text_position", 0.8
                            riser_markers.append({
                                "name": marker["name"], "spec": marker["spec"], "x": x, "y": y, "grid": gp,
                                "storey": storey, "elev": round(elev, 3), "height": height,
                                "layer": layer, "title": title, "src": mk_src(layer),
                                "record": mrec, "raw_text": txt, "method": method, "conf": conf,
                                "material_hint": marker.get("material_hint"),
                                "connection_hint": marker.get("connection_hint"),
                            })
                            mep_stats["plan_markers"] += 1
                            continue
                    # v2.7②：系统图立管（编号 + 管径 + 起终标高），不依赖轴网坐标
                    if scope_kind == "mep_system":
                        rsys = mep_rules.parse_riser_system_line(txt)
                        if rsys:
                            mrec = _mep_record_from_label(layer, rsys["name"], rsys["spec"], title, txt,
                                                          rsys.get("material_hint"), rsys.get("connection_hint"))
                            if not mrec or mrec["kind"] not in ("pipe", "conduit"):
                                unmatched.append({"sheet": no, "layer": layer, "text": txt,
                                                  "reason": "系统图立管标注无法解析管径/配管规格"}); continue
                            px, py = pos_of(it) or (0.0, 0.0)
                            riser_sys_pending.append({
                                "name": rsys["name"], "spec": rsys["spec"], "z1": rsys["z1"], "z2": rsys["z2"],
                                "x": round(px, 3), "y": round(py, 3), "storey": storey, "layer": layer,
                                "title": title, "src": mk_src(layer), "record": mrec, "raw_text": txt,
                                "material_hint": rsys.get("material_hint"),
                                "connection_hint": rsys.get("connection_hint"),
                            })
                            mep_stats["system_risers"] += 1
                            continue
                    m = RE_MEP_LINEAR.match(txt)
                    method, conf = "anchor", 0.92
                    is_system_vertical = False
                    if scope_kind == "mep_system":
                        is_vertical = bool(
                            m and m.group(3).upper() == m.group(5).upper()
                            and abs(float(m.group(4)) - float(m.group(6))) > 0.5)
                        if not is_vertical:
                            scope_stats["rejected_labels"] += 1
                            scope_stats["rejected_by_scope"]["mep_system_non_vertical"] = (
                                scope_stats["rejected_by_scope"].get("mep_system_non_vertical", 0) + 1)
                            scope_stats["rejected_by_role"]["mep"] = scope_stats["rejected_by_role"].get("mep", 0) + 1
                            if len(scope_stats["rejected_samples"]) < 40:
                                scope_stats["rejected_samples"].append({
                                    "sheet": no, "title": title, "scope": "mep_system_non_vertical",
                                    "layer": layer, "role": "mep", "text": txt[:90],
                                })
                            continue
                        is_system_vertical = True
                    if m:
                        name, spec, ga, za, gb, zb = m.group(1), m.group(2).strip(), m.group(3).upper(), float(m.group(4)), m.group(5).upper(), float(m.group(6))
                        if ga not in sheet_grid or gb not in sheet_grid:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                    else:
                        if any(k in txt for k in ("示意", "仅示意", "系统图")):
                            continue
                        m0 = RE_MEP_NOSPAN.match(txt)
                        if not m0:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        name, spec = m0.group(1), m0.group(2).strip()
                        # v2.7：规格校验交给规则引擎（DN/De/dn/Φ/D×t/PC/SC/JDG/KBG/MT/EMT/FPC/PVC）
                        if not mep_rules.parse_diameter_spec(spec):
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        seg = _nearest_grid_segment(pos, sheet_grid, 1.2)
                        if not seg:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt, "reason": "未找到邻近轴线管段"}); continue
                        ga, gb = seg; x1, y1 = sheet_grid[ga]; x2, y2 = sheet_grid[gb]
                        za = zb = round(elev + 1.0, 3); method, conf = "inferred_span", 0.76
                    mrec = _mep_record_from_label(layer, name, spec, title, txt)
                    if mrec and mrec["kind"] in ("pipe", "conduit"):
                        base = {"discipline": "mep", "system": mrec["system"], "subsystem": mrec["subsystem"],
                                "storey": storey, "name": name, "kind": mrec["kind"], "category": mrec["category"],
                                "geometry": {"x1": x1, "y1": y1, "z1": za, "x2": x2, "y2": y2, "z2": zb},
                                "source": src, "confidence": conf}
                        base.update(mrec["top"])
                        base["geometry"].update(mrec["geom"])
                        plan_zero = math.hypot(x2 - x1, y2 - y1) < 0.05
                        if (is_system_vertical or (plan_zero and abs(zb - za) > 0.5)):
                            lo, hi = min(za, zb), max(za, zb)
                            base.update({
                                "is_riser": True, "riser_id": name, "system_no": name,
                                "riser_source": {"system": dict(src, text=txt)},
                                "riser_base_z": round(lo, 3), "riser_top_z": round(hi, 3),
                                "riser_height_m": round(hi - lo, 3),
                                "spans_storeys": mep_rules.covered_storeys_for((lo, hi), storeys),
                                "riser_grid": ga if is_system_vertical else "",
                                "riser_note": "系统图轴网式竖向立管",
                            })
                            base["geometry"]["riser_mark"] = "系统图竖向立管（轴网式）"
                            el = add(base, method)
                            if el and is_system_vertical:
                                axis_risers[name.upper()] = el
                        else:
                            add(base, method)
                    elif "×" in spec:
                        m2 = re.match(r"(\d+)×(\d+)", spec)
                        if not m2:
                            unmatched.append({"sheet": no, "layer": layer, "text": txt}); continue
                        w_mm, h_mm = int(m2.group(1)), int(m2.group(2))
                        sysname, subsystem = mep_rules.classify_mep_system(layer, name, title)
                        base = {"discipline": "mep", "system": sysname, "subsystem": subsystem, "storey": storey,
                                "name": name, "geometry": {"x1": x1, "y1": y1, "z1": za, "x2": x2, "y2": y2, "z2": zb},
                                "source": src, "confidence": conf}
                        if sysname in ("空调风", "防排烟", "通风"):
                            cat = {"空调风": "空调风管", "防排烟": "防排烟风管", "通风": "通风风管"}.get(sysname, "空调风管")
                            base.update({"kind": "duct", "category": cat, "material": "galvanized_steel"})
                            base["geometry"].update({"width_mm": w_mm, "height_mm": h_mm})
                            add(base, method)
                        else:
                            base.update({"kind": "cable_tray", "category": "电缆桥架", "material": "steel"})
                            base["geometry"].update({"width_mm": w_mm, "height_mm": h_mm})
                            add(base, method)
                    else:
                        unmatched.append({"sheet": no, "layer": layer, "text": txt})
            except Exception as ex:  # 单个标注解析失败不拖垮整张图
                unmatched.append({"sheet": no, "layer": layer, "text": txt, "error": str(ex)})

        # ---------- 3) 梁原位标注：关联到最近梁，单独保存不覆盖集中标注 ----------
        for it in sheet_originals:
            if not sheet_beams:
                continue
            if not (REBAR_TOK.search(it["txt"]) or "@" in it["txt"]):
                continue
            p2 = pos_of(it)
            if p2 is None:
                continue
            best = None
            for b in sheet_beams:
                g = b["geometry"]
                d = _point_to_seg_dist(p2[0], p2[1], g["x1"], g["y1"], g["x2"], g["y2"])
                if best is None or d < best[0]:
                    best = (d, b)
            if best and best[0] <= 1.5:
                rb = best[1].setdefault("rebar", {})
                orig = rb.setdefault("original", [])
                if it["txt"] not in orig:
                    orig.append(it["txt"])
                    rec["original_annotations"] += 1
                    rec["methods"]["beam_original"] = rec["methods"].get("beam_original", 0) + 1

    # ---------- v2.7：平面立管标记 ↔ 系统图立管参数 合并（GQI 水系统图工作流） ----------
    marker_groups: Dict[str, List[Dict[str, Any]]] = {}
    for mk in riser_markers:
        marker_groups.setdefault(mk["name"].upper(), []).append(mk)
    sys_map: Dict[str, Dict[str, Any]] = {}
    for rs in riser_sys_pending:
        sys_map[rs["name"].upper()] = rs

    for key, mks in marker_groups.items():
        mks_sorted = sorted(mks, key=lambda m: (m["elev"], m["storey"]))
        base_mk = mks_sorted[0]
        sys = sys_map.get(key)
        axis_el = axis_risers.get(key)
        plan_storeys: List[str] = []
        for m in mks_sorted:
            if m["storey"] not in plan_storeys:
                plan_storeys.append(m["storey"])
        plan_src = dict(base_mk["src"], text=base_mk["raw_text"], grid=base_mk["grid"])
        if axis_el is not None:
            # 系统图轴网式立管已在主循环加入：用平面标记补齐平面坐标/楼层覆盖/来源
            ag = axis_el["geometry"]
            lo, hi = sorted([float(ag.get("z1", 0.0)), float(ag.get("z2", 0.0))])
            ag["x1"] = ag["x2"] = round(float(base_mk["x"]), 3)
            ag["y1"] = ag["y2"] = round(float(base_mk["y"]), 3)
            axis_el["storey"] = base_mk["storey"]
            axis_el["spans_storeys"] = mep_rules.covered_storeys_for((lo, hi), storeys)
            prev_sys = (axis_el.get("riser_source") or {}).get("system") or {}
            axis_el["riser_source"] = {"system": prev_sys, "plan": plan_src}
            axis_el["source_plan"] = base_mk["src"]
            axis_el["riser_grid"] = base_mk["grid"] or axis_el.get("riser_grid", "")
            axis_el["plan_storeys"] = plan_storeys
            axis_el["recognition_method"] = "riser_merge"
            mep_stats["merged"] += 1
            rec["methods"]["riser_merge"] = rec["methods"].get("riser_merge", 0) + 1
            continue
        if sys is not None:
            # 系统图有显式材质/连接线索时优先系统图记录，否则优先平面标记记录
            use_rec = sys["record"]
            if (base_mk.get("material_hint") or base_mk.get("connection_hint")) and not (
                    sys.get("material_hint") or sys.get("connection_hint")):
                use_rec = base_mk["record"]
            lo, hi = min(float(sys["z1"]), float(sys["z2"])), max(float(sys["z1"]), float(sys["z2"]))
            spans = mep_rules.covered_storeys_for((lo, hi), storeys)
            el = {"kind": use_rec["kind"], "category": use_rec["category"], "discipline": "mep",
                  "system": use_rec["system"], "subsystem": use_rec["subsystem"],
                  "storey": base_mk["storey"], "name": sys["name"],
                  "geometry": {"x1": round(float(base_mk["x"]), 3), "y1": round(float(base_mk["y"]), 3),
                               "z1": round(lo, 3), "x2": round(float(base_mk["x"]), 3),
                               "y2": round(float(base_mk["y"]), 3), "z2": round(hi, 3)},
                  "source": dict(sys["src"]), "source_plan": base_mk["src"], "confidence": 0.95,
                  "is_riser": True, "riser_id": sys["name"], "system_no": sys["name"],
                  "riser_grid": base_mk["grid"], "plan_storeys": plan_storeys,
                  "spans_storeys": spans, "riser_base_z": round(lo, 3), "riser_top_z": round(hi, 3),
                  "riser_height_m": round(hi - lo, 3),
                  "riser_source": {"plan": plan_src,
                                    "system": dict(sys["src"], text=sys["raw_text"], z1=lo, z2=hi)},
                  "riser_note": "平面图立管标记 + 系统图立管参数合并"}
            el["geometry"].update(use_rec["geom"])
            el.update(use_rec["top"])
            rec_el = add(el, "riser_merge")
            if rec_el:
                mep_stats["merged"] += 1
        else:
            # 只有平面标记：按标记出现的楼层范围生成（最低层底 → 最高层顶），并在告警中提示缺系统图
            use_rec = base_mk["record"]
            max_mk = max(mks_sorted, key=lambda m: m["elev"])
            lo = float(base_mk["elev"])
            hi = float(max_mk["elev"]) + float(max_mk["height"])
            spans = mep_rules.covered_storeys_for((lo, hi), storeys)
            el = {"kind": use_rec["kind"], "category": use_rec["category"], "discipline": "mep",
                  "system": use_rec["system"], "subsystem": use_rec["subsystem"],
                  "storey": base_mk["storey"], "name": base_mk["name"],
                  "geometry": {"x1": round(float(base_mk["x"]), 3), "y1": round(float(base_mk["y"]), 3),
                               "z1": round(lo, 3), "x2": round(float(base_mk["x"]), 3),
                               "y2": round(float(base_mk["y"]), 3), "z2": round(hi, 3)},
                  "source": dict(base_mk["src"]), "source_plan": base_mk["src"], "confidence": 0.8,
                  "is_riser": True, "riser_id": base_mk["name"], "system_no": base_mk["name"],
                  "riser_grid": base_mk["grid"], "plan_storeys": plan_storeys,
                  "spans_storeys": spans, "riser_base_z": round(lo, 3), "riser_top_z": round(hi, 3),
                  "riser_height_m": round(hi - lo, 3),
                  "riser_source": {"plan": plan_src},
                  "riser_note": "缺系统图标高/管径参数，按平面立管标记与楼层高度生成"}
            el["geometry"].update(use_rec["geom"])
            el.update(use_rec["top"])
            rec_el = add(el, "riser_plan_only")
            if rec_el:
                mep_stats["plan_only"] += 1

    # 系统图有立管、平面图无标记：兜底保留，提示需补平面圆圈/编号
    for key, sys in sys_map.items():
        if key in marker_groups:
            continue
        use_rec = sys["record"]
        lo, hi = min(float(sys["z1"]), float(sys["z2"])), max(float(sys["z1"]), float(sys["z2"]))
        spans = mep_rules.covered_storeys_for((lo, hi), storeys)
        el = {"kind": use_rec["kind"], "category": use_rec["category"], "discipline": "mep",
              "system": use_rec["system"], "subsystem": use_rec["subsystem"],
              "storey": sys["storey"], "name": sys["name"],
              "geometry": {"x1": sys["x"], "y1": sys["y"], "z1": round(lo, 3),
                           "x2": sys["x"], "y2": sys["y"], "z2": round(hi, 3)},
              "source": dict(sys["src"]), "confidence": 0.82,
              "is_riser": True, "riser_id": sys["name"], "system_no": sys["name"],
              "riser_grid": "", "spans_storeys": spans, "riser_base_z": round(lo, 3),
              "riser_top_z": round(hi, 3), "riser_height_m": round(hi - lo, 3),
              "riser_source": {"system": dict(sys["src"], text=sys["raw_text"], z1=lo, z2=hi)},
              "riser_note": "缺平面立管标记，按系统图文字位置兜底（GQI 需补平面立管圆）"}
        el["geometry"].update(use_rec["geom"])
        el.update(use_rec["top"])
        rec_el = add(el, "riser_system_only")
        if rec_el:
            mep_stats["system_only"] += 1

    # v2.7：阀门按最近管道继承系统/管材/连接方式（同距优先同系统）
    pipe_els = [e for e in elements if e.get("kind") == "pipe"]
    for v in [e for e in elements if e.get("kind") == "valve"]:
        vg = v.get("geometry") or {}
        vx, vy = float(vg.get("x", 0.0)), float(vg.get("y", 0.0))
        best = None
        for pe in pipe_els:
            pg = pe["geometry"]
            d = _point_to_seg_dist(vx, vy, float(pg["x1"]), float(pg["y1"]), float(pg["x2"]), float(pg["y2"]))
            score = d - (0.5 if pe.get("system") == v.get("system") else 0.0)
            if best is None or score < best[0]:
                best = (score, d, pe)
        if best and best[1] <= 2.5:
            pe = best[2]
            v["system"] = pe.get("system", v.get("system"))
            v["subsystem"] = pe.get("subsystem", "")
            for k in ("pipe_type", "pipe_type_key", "material", "material_cn", "material_group", "connection"):
                if pe.get(k):
                    v[k] = pe[k]
            v["connection_basis"] = f"阀门随最近管道 {pe.get('name')} 继承（距 {best[1]:.2f}m）"
            v.setdefault("diameter_label", vg.get("diameter_label") or f"DN{float(vg.get('diameter_mm', 100)):g}")

    # v2.7：安装统计汇总
    for e in elements:
        if e.get("discipline") != "mep":
            continue
        if e.get("kind") == "pipe":
            pt = e.get("pipe_type") or e.get("material_cn") or e.get("material") or "未分类"
            mep_stats["pipe_types"][pt] = mep_stats["pipe_types"].get(pt, 0) + 1
            cn = e.get("connection") or "未判定"
            mep_stats["connections"][cn] = mep_stats["connections"].get(cn, 0) + 1
            lab = (e.get("geometry") or {}).get("diameter_system") or "DN"
            mep_stats["diameter_formats"][lab] = mep_stats["diameter_formats"].get(lab, 0) + 1
        elif e.get("kind") == "conduit":
            pt = e.get("material_cn") or e.get("conduit_type") or "配管"
            mep_stats["pipe_types"][pt] = mep_stats["pipe_types"].get(pt, 0) + 1
    mep_stats["risers"] = sum(1 for e in elements if e.get("kind") in ("pipe", "conduit") and mep_rules.is_riser(e))
    mep_stats["warnings"] = []
    for e in elements:
        if e.get("is_riser") and (e.get("riser_note") or "").startswith(("缺平面", "缺系统图")):
            mep_stats["warnings"].append({"id": e.get("id"), "name": e.get("name"), "warning": e.get("riser_note")})
    # 阀门继承仅在存在管道时调整；系统/材质/连接统计在继承后再补一遍阀门不计入管道统计

    # v2.8：按结构说明/楼层强度表解析混凝土强度等级、抗渗等级、混凝土种类与保护层；补全柱墙配筋字段
    for _e in elements:
        if _e.get("discipline") not in ("structure", "architecture"):
            continue
        if _e.get("kind") in ("door", "window", "equipment", "valve"):
            continue
        _cat, _kind = _e.get("category", ""), _e.get("kind", "")
        _fallback = _e.pop("fallback_concrete_grade", "")
        if _cat == "砌体墙":
            _res = civil_rules.resolve_concrete(_cat, _kind, _e.get("storey", ""), "", civil_notes)
        else:
            _explicit = _e.get("concrete_grade") if _e.get("concrete_explicit") else ""
            _res = civil_rules.resolve_concrete(_cat, _kind, _e.get("storey", ""), _explicit, civil_notes,
                                                _e.get("concrete_durability", "") if _explicit else "")
            if (not _explicit and _fallback and _res.get("concrete_grade_source", "").startswith("默认值")):
                _res.update({"concrete_grade": _fallback, "concrete_grade_source": f"默认值（{_cat}常用 {_fallback}，需复核）"})
        _e.update(_res)
        _cover, _cover_src = civil_rules.resolve_cover(_cat, _kind, civil_notes, default_mm=int(DEFAULT_SETTINGS.get("concrete_cover_mm", 25)))
        _e["concrete_cover_mm"] = _cover
        _e["concrete_cover_source"] = _cover_src
        _e.pop("concrete_explicit", None)
        if _kind in ("column", "wall"):
            # 保证柱墙 rebar 是 dict 且向后兼容 main/stirrup
            if not isinstance(_e.get("rebar"), dict):
                _e["rebar"] = {}
            if _kind == "wall" and _cat == "剪力墙":
                _e["rebar"].setdefault("faces", 2)

    rec["civil_materials"] = {
        "concrete_grades": sorted({str(_e.get("concrete_grade")) for _e in elements if _e.get("concrete_grade")}),
        "concrete_types": sorted({str(_e.get("concrete_type")) for _e in elements if _e.get("concrete_type")}),
        "columns": sum(1 for _e in elements if _e.get("kind") == "column"),
        "shear_walls": sum(1 for _e in elements if _e.get("kind") == "wall" and _e.get("category") == "剪力墙"),
        "edge_members": sum(1 for _e in elements if _e.get("wall_member_type")),
        "with_column_layout_rebar": sum(1 for _e in elements if _e.get("kind") == "column" and (_e.get("rebar") or {}).get("main_detail")),
        "with_wall_tie": sum(1 for _e in elements if _e.get("kind") == "wall" and (_e.get("rebar") or {}).get("tie")),
    }

    # 未找到洞口的门窗去掉 None host_id（避免宿主校验失败）
    for e in elements:
        if e["geometry"].get("host_id") is None:
            e["geometry"].pop("host_id", None)

    rec["low_confidence_count"] = len(low_conf)
    rec["low_confidence_sample"] = sorted(low_conf, key=lambda x: x["confidence"])[:30]

    if max_floor == 2 and not has_roof:
        project = "两层框架建筑（CAD 自动提取）"
    elif max_floor == 4 and has_roof:
        project = "四层框架-剪力墙综合楼（CAD 自动提取）"
    else:
        project = f"{max_floor}层建筑{'（含屋面层）' if has_roof else ''}（CAD 自动提取）"
    spec = {
        "meta": {
            "tool": "cad-building-modeler/extract",
            "version": VERSION,
            "project": project,
            "generated_at": "2026-12-21",
            "source_segment_dir": str(seg_dir),
            "civil_notes": civil_notes,
            "extraction": {"sheets": len(sheets), "elements": len(elements), "parsed_labels": parsed,
                           "unmatched_count": len(unmatched), "unmatched": unmatched[:60],
                           "recognition": rec},
        },
        "settings": {**DEFAULT_SETTINGS, "seismic_level": civil_notes.get("seismic_level", ""),
                     "bar_anchor_mode": "code_table", "civil_rules_version": civil_rules.RULES_VERSION},
        "storeys": storeys,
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