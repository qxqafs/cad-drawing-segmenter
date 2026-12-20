#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cad_relations.py — 跨图关联识别 + 剖面图 ↔ 配筋图一致性核对（零第三方依赖）

解决的问题：一套施工图拆成单张之后，图纸之间是否“对得上”？
  1. 系统图 ↔ 平面图：同专业（给排水/电气/暖通）+ 共同编号（WL-1、PL-1、AL1、AP1…）
  2. 大样图 ↔ 平面图：图号引用（详见建施-20）、大样索引（大样A / 节点①）、关键词（楼梯/卫生间/墙身…）
  3. 平面图/配筋图 ↔ 剖面图：剖切索引（1-1、2-2、A-A）
  4. 土建剖面图 ↔ 配筋图 是否对应：按共同梁编号（KL1 / WKL2…）逐项核对
       截面尺寸 b×h、箍筋 Φ@100/200(n)、上部纵筋、下部纵筋、侧面筋（G/N）
  5. 缺口提示：有剖切符号没剖面图、有剖面图没出处、引用了不存在的图号、系统图没有平面图…

输入是 cad_segmenter 组装的轻量 sheet 列表（含每张图的文字、分类结果），输出可直接 JSON 序列化：
  {"meta":…, "links":[…], "missing":[…], "consistency":[…], "summary":{…}}
"""
from __future__ import annotations

import datetime as _dt
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import cad_rules
from cad_rules import clean_text, compact

VERSION = cad_rules.VERSION


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sheet_texts(sheet: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for t in sheet.get("texts") or []:
        if isinstance(t, dict):
            txt = str(t.get("text", ""))
            x, y = t.get("x", 0.0), t.get("y", 0.0)
        else:
            txt = str(getattr(t, "text", ""))
            x, y = getattr(t, "x", 0.0), getattr(t, "y", 0.0)
        out.append({"text": txt, "x": float(x or 0.0), "y": float(y or 0.0)})
    return out


def _floor_key(sheet: Dict[str, Any]) -> str:
    return str(sheet.get("floor_key") or "未识别")


def _floor_compatible(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    ka, kb = _floor_key(a), _floor_key(b)
    loose = {"未识别", "通用", "unknown", ""}
    if ka in loose or kb in loose:
        return True
    return ka == kb


def _building_compatible(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    ba, bb = compact(a.get("building") or ""), compact(b.get("building") or "")
    return not (ba and bb and ba != bb)


def _label(sheet: Dict[str, Any]) -> str:
    return f"#{int(sheet.get('sheet_id', 0)):02d} {sheet.get('title') or sheet.get('drawing_type') or '未命名'}"


# ---------------------------------------------------------------------------
# 图号归一化
# ---------------------------------------------------------------------------

def norm_dwgno(value: str) -> str:
    """图号归一化：去空格/连接符、大写、去前导零。结施-05 / 结施05 / 结施-5 → 结施5。"""
    c = compact(value).upper().replace("—", "-").replace("－", "-")
    c = re.sub(r"[-_/\s]", "", c)
    m = re.match(r"^([\u4e00-\u9fa5A-Z]+?)0*(\d+)([A-Z]?)$", c)
    if m:
        return m.group(1) + str(int(m.group(2))) + m.group(3)
    return c


# ---------------------------------------------------------------------------
# 图纸角色判定
# ---------------------------------------------------------------------------

def is_section_sheet(s: Dict[str, Any]) -> bool:
    code = str(s.get("drawing_type_code") or "")
    t = compact(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
    return code in ("arch_section", "struct_section") or bool(
        re.search(r"剖面图|剖面详图|剖面配筋图|截面图", t))


def is_system_sheet(s: Dict[str, Any]) -> bool:
    code = str(s.get("drawing_type_code") or "")
    t = compact(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
    return code == "generic_system" or bool(re.search(r"系统图|原理图|系统示意图", t))


def is_detail_sheet(s: Dict[str, Any]) -> bool:
    if is_section_sheet(s) or is_system_sheet(s):
        return False
    code = str(s.get("drawing_type_code") or "")
    t = compact(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
    if code.endswith("_detail") or code in ("arch_window_door", "generic_detail"):
        return True
    return bool(re.search(r"大样图?|详图|节点图", t))


def is_plan_sheet(s: Dict[str, Any]) -> bool:
    if is_section_sheet(s) or is_detail_sheet(s) or is_system_sheet(s):
        return False
    code = str(s.get("drawing_type_code") or "")
    t = compact(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
    if code.endswith("_notes") or code in ("generic_notes", "generic_table"):
        return False
    if re.search(r"总说明|设计说明|门窗表|做法表|装修表", t):
        return False
    return bool(re.search(r"平面图|布置图|配筋图|施工图", t)) or code.endswith("_plan") or "plan" in code


# ---------------------------------------------------------------------------
# 安装专业（给排水 / 电气 / 暖通）：系统图 ↔ 大样图 ↔ 平面图
# ---------------------------------------------------------------------------

INSTALL_DISCIPLINES = ("给排水", "电气", "暖通")

_INSTALL_DETAIL_KEYWORDS = [
    "生活水泵房", "生活泵房", "消防泵房", "喷淋泵房", "稳压泵房", "水泵房", "泵房",
    "水箱间", "水池", "吸水坑", "报警阀间", "管道井", "管井", "水井", "电井", "电气竖井",
    "配电间", "配电室", "变配电室", "变配电间", "发电机房", "柴油发电机房", "弱电间",
    "进线间", "消控室", "消防控制室", "风机房", "空调机房", "新风机房", "冷冻机房",
    "制冷机房", "锅炉房", "换热站", "冷却塔", "设备机房", "卫生间", "厨房",
    "配电箱", "控制箱", "报警阀", "消火栓箱", "桥架", "风管", "水管",
]


def install_subsystems(s: Dict[str, Any]) -> List[str]:
    """安装专业子系统标签（给水/排水/消防/强电/弱电/火灾报警/空调水/空调风/防排烟…）。

    只取图名+图种，不用正文，避免平面图说明文字里的其它系统词造成误判。
    """
    disc = str(s.get("discipline") or "")
    t = compact(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
    out: List[str] = []

    def add(*tags: str) -> None:
        for tag in tags:
            if tag not in out:
                out.append(tag)

    if disc == "给排水":
        if re.search(r"生活水泵房|生活泵房|给水泵房|水箱间", t):
            add("给水")
        if re.search(r"消防泵房|喷淋泵房", t):
            add("消防")
        if re.search(r"排水泵房|污水泵房|废水泵房", t):
            add("排水")
        if "给排水" in t:
            add("给水", "排水")
        # “消防给水”属于消防系统，不能因为含“给水”再算一次生活给水
        tx = re.sub(r"(?:消防|消火栓|喷淋)给水", "", t)
        if re.search(r"给水|冷水|热水|直饮水|中水", tx):
            add("给水")
        if re.search(r"排水|污水|废水|污废水|雨水|冷凝水", tx):
            add("排水")
        if re.search(r"消防|消火栓|喷淋|自动喷水|气体灭火|灭火", t):
            add("消防")
    elif disc == "电气":
        if re.search(r"强电|配电|变配电|照明|动力|应急照明|充电桩|发电机", t):
            add("强电")
        if re.search(r"弱电|智能化|综合布线|网络|电话|电视|安防|监控|门禁|广播|信息|数据", t):
            add("弱电")
        if re.search(r"火灾报警|消防报警|火灾自动报警|消防控制|消防联动|报警系统", t):
            add("火灾报警")
        if re.search(r"防雷|接地", t):
            add("防雷接地")
    elif disc == "暖通":
        if re.search(r"空调水|冷冻水|冷却水|冷热源|换热", t):
            add("空调水")
        if re.search(r"空调风|风管|风机盘管|风口|新风|空调末端", t):
            add("空调风")
        if re.search(r"防排烟|排烟|加压送风|正压送风", t):
            add("防排烟")
        if re.search(r"通风|排风|送风", t):
            add("通风")
        if re.search(r"采暖|地暖|供暖|散热器", t):
            add("采暖")
        if "空调" in t and not any(k in t for k in (
                "空调水", "空调风", "冷冻水", "冷却水", "风管", "风口", "冷冻", "冷却")):
            add("空调水", "空调风")
    return out


def subsystem_overlap(a: Dict[str, Any], b: Dict[str, Any]) -> List[str]:
    sa, sb = install_subsystems(a), install_subsystems(b)
    if not sa or not sb:
        return []
    return [x for x in sa if x in sb]


def subsystems_compatible(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """双方都有明确子系统且完全不相交 → 不兼容；任一方未识别子系统 → 兼容。"""
    sa, sb = install_subsystems(a), install_subsystems(b)
    if not sa or not sb:
        return True
    return bool(set(sa) & set(sb))


def is_install_detail_sheet(s: Dict[str, Any]) -> bool:
    """安装专业大样/详图：专业属于给排水/电气/暖通，或图名是泵房、管井、配电间等安装节点。"""
    if not is_detail_sheet(s):
        return False
    if str(s.get("discipline") or "") in INSTALL_DISCIPLINES:
        return True
    t = compact(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
    return bool(re.search(r"泵房|水泵房|水箱间|管道井|管井|配电间|配电室|变配电|弱电间|消控室|消防控制室|风机房|空调机房|冷冻机房|制冷机房|换热站|报警阀间", t))


def is_install_plan_sheet(s: Dict[str, Any]) -> bool:
    return is_plan_sheet(s) and str(s.get("discipline") or "") in INSTALL_DISCIPLINES


# 立管/管线编号：各层平面都可能出现，不能单独作为“大样图跨层适用”的依据
_INSTALL_RISER_PREFIXES = {"JL", "WL", "PL", "FL", "YL", "XL", "RL", "TL", "NL", "SL",
                           "XP", "ZP", "XH", "ZP", "PY", "PF", "SF", "BF", "RF"}


def is_equipment_code(code: str) -> bool:
    """AL1/AP1/RD1/TP1/HL1/KT1/SB1/XB1… 设备或回路编号（不是各层重复的立管）。"""
    m = re.match(r"^([A-Za-z]+)\d+$", str(code or ""))
    return bool(m) and m.group(1).upper() not in _INSTALL_RISER_PREFIXES


# ---------------------------------------------------------------------------
# 一、图号引用 / 大样索引 / 剖切索引
# ---------------------------------------------------------------------------

_DWG_REF_RE = re.compile(
    r"(?:详见|参见|另见|见|参照|参看|按|同)\s*"
    r"((?:建施|结施|水施|电施|暖施|通施|总施|装施|建筑|结构|给排水|电气|暖通)[-_]?\d{1,3}(?:[-_.]\d{1,2})?[A-Za-z]?)"
)
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_ID = r"(?:[A-Za-z]|\d{1,2}|[①-⑳])"
_DETAIL_ID_PATTERNS = [
    re.compile(r"(?:详见|参见|另见|见|参)\s*(?:大样|详图|节点)\s*(" + _ID + r")"),
    re.compile(r"(?:大样|详图|节点)\s*(" + _ID + r")(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])(" + _ID + r")\s*(?:大样|详图|节点)"),
]
_CUT_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]|\d{1,2})\s*[-—–]\s*\1(?![A-Za-z0-9])")


def _norm_detail_id(token: str) -> str:
    token = token.strip()
    if token in _CIRCLED:
        return str(_CIRCLED.index(token) + 1)
    if token.isdigit():
        return str(int(token))
    return token.upper()


def extract_drawing_refs(texts: Sequence[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """返回 [(原始图号, 归一化图号), …]"""
    out: List[Tuple[str, str]] = []
    seen = set()
    for t in texts:
        s = compact(clean_text(t["text"]))
        for m in _DWG_REF_RE.finditer(s):
            raw = m.group(1)
            key = norm_dwgno(raw)
            if key and key not in seen:
                seen.add(key)
                out.append((raw, key))
    return out


def extract_detail_refs(texts: Sequence[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """返回 [(索引, 命中原文), …]"""
    out: List[Tuple[str, str]] = []
    seen = set()
    for t in texts:
        s = compact(clean_text(t["text"]))
        if not re.search(r"大样|详图|节点", s):
            continue
        for rx in _DETAIL_ID_PATTERNS:
            for m in rx.finditer(s):
                key = _norm_detail_id(m.group(1))
                if key and key not in seen:
                    seen.add(key)
                    out.append((key, s[:40]))
    return out


def extract_cut_indices(texts: Sequence[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for t in texts:
        s = compact(clean_text(t["text"]))
        for m in _CUT_RE.finditer(s):
            key = f"{m.group(1).upper()}-{m.group(1).upper()}"
            if key not in out:
                out.append(key)
    return out


def _norm_cut(token: str) -> str:
    x = token.upper()
    return f"{x}-{x}"


def detail_keywords(title: str) -> List[str]:
    """从大样图图名提取检索关键词：一层楼梯大样图 → [楼梯]；一层卫生间大样图 → [卫生间]。"""
    t = compact(clean_text(title or ""))
    if not t:
        return []
    known = ["楼梯间", "楼梯", "卫生间", "厨房", "墙身", "门窗", "屋面", "阳台", "雨篷",
             "散水", "坡道", "电梯", "管道井", "机房", "女儿墙", "变形缝", "后浇带", "空调板",
             "生活水泵房", "生活泵房", "消防泵房", "喷淋泵房", "水泵房", "泵房", "水箱间",
             "报警阀间", "管井", "水井", "电井", "电气竖井", "配电间", "配电室", "变配电室",
             "发电机房", "弱电间", "进线间", "消控室", "消防控制室", "风机房", "空调机房",
             "冷冻机房", "制冷机房", "锅炉房", "换热站", "冷却塔", "设备机房",
             "配电箱", "控制箱", "报警阀", "消火栓箱", "桥架", "风管", "水管"]
    hits = [k for k in known if k in t]
    if hits:
        # 只保留最具体的词：标题“风机房大样图”只取“风机房”，不再用泛词“机房”去匹配“空调机房”
        hits = [k for k in hits if not any(k != o and k in o for o in hits)]
        return sorted(set(hits), key=lambda k: (-len(k), known.index(k)))
    residue = re.sub(r"^[0-9一二三四五六七八九十~]+层", "", t)
    residue = re.sub(r"(?:结构|建筑|给排水|电气|暖通)?(?:大样图?|详图|节点图|图)$", "", residue)
    residue = re.sub(r"^[A-Za-z0-9①-⑳]+", "", residue)
    if len(residue) >= 2 and residue not in ("大样", "详图", "节点"):
        return [residue]
    return []


# ---------------------------------------------------------------------------
# 二、系统图 ↔ 平面图：立管/回路编号抽取
# ---------------------------------------------------------------------------

_CODE_BLACKLIST = {
    "DN", "DE", "SC", "RC", "PVC", "PPR", "PE", "PEX", "UPVC", "HDPE",
    "HRB", "HPB", "CRB", "LED", "YJV", "BV", "KVV", "RVV", "WDZ", "NH", "ZR",
    "GRC", "ALC", "JX", "MCC", "PLC", "UPS",
}


def extract_codes(texts: Sequence[Dict[str, Any]]) -> Dict[str, str]:
    """抽取 WL-1 / PL-1 / XL-1 / AL1 / AP1 这类编号 → {归一化: 原文}。"""
    codes: Dict[str, str] = {}
    for t in texts:
        s = compact(clean_text(t["text"]))
        for m in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z]{2,4})[-_]?(\d{1,3})(?![A-Za-z0-9])", s):
            pre = m.group(1).upper()
            if pre in _CODE_BLACKLIST:
                continue
            key = pre + str(int(m.group(2)))
            if key not in codes:
                codes[key] = m.group(0).upper()
    return codes


# ---------------------------------------------------------------------------
# 三、梁平法标注解析（集中标注 / 剖面标注）
# ---------------------------------------------------------------------------

_BEAM_LABEL_RE = re.compile(
    r"(?<![A-Z0-9])(WKL|KZL|JZL|JSL|JLL|KL|LL|XL|L)\d+[A-Za-z]?(?:\(\d+[A-Za-z]?\))?"
)
_DIM_RE = re.compile(r"(\d{2,4})\s*[×xX*]\s*(\d{2,4})")
_STIRRUP_RE = re.compile(
    r"([ΦA-Za-z]?\d{1,2})\s*@\s*(\d{2,4})(?:\s*/\s*(\d{2,4}))?\s*(?:\((\d{1,2})\))?"
)
_SIDE_RE = re.compile(r"(?<![A-Za-z])([GN])\s*(\d+)\s*Φ\s*(\d{1,2})")
_BAR_GROUP_RE = re.compile(
    r"(?<![GN0-9A-Za-z])(\d+)\s*Φ\s*(\d{1,2})(?:\s*\+\s*(\d+)\s*Φ\s*(\d{1,2}))?"
)
_UP_RE = re.compile(r"上部|上铁|上排|面筋|顶筋")
_DOWN_RE = re.compile(r"下部|下铁|下排|底筋")


def _rebar_clean(text: str) -> str:
    """钢筋等级字母写法归一：2C25 → 2Φ25（C=HRB400），不动 HRB400 等文本。"""
    s = clean_text(text)
    s = re.sub(r"(?<=\d)\s*[Cc]\s*(?=\d{1,2}(?!\d))", "Φ", s)
    return s


def _beam_base(label: str) -> str:
    base = re.sub(r"\(\d+[A-Za-z]?\)", "", label.upper())
    m = re.match(r"^([A-Z]+)0*(\d+)([A-Za-z]?)$", base)
    if m:
        return m.group(1) + str(int(m.group(2))) + m.group(3).upper()
    return base


def _norm_bars(pairs: Iterable[Tuple[int, int]]) -> Tuple[Tuple[int, int], ...]:
    return tuple(sorted(set(pairs)))


def _fmt_bars(bars: Optional[Sequence[Tuple[int, int]]]) -> str:
    if not bars:
        return ""
    return "+".join(f"{c}Φ{d}" for c, d in sorted(bars))


def _parse_stirrup(s: str) -> Tuple[Optional[Dict[str, Any]], str]:
    m = _STIRRUP_RE.search(s)
    if not m:
        return None, s
    dia_m = re.search(r"\d+", m.group(1))
    if not dia_m:
        return None, s
    d: Dict[str, Any] = {
        "dia": int(dia_m.group(0)),
        "p": int(m.group(2)),
        "s": int(m.group(3)) if m.group(3) else None,
        "legs": int(m.group(4)) if m.group(4) else None,
    }
    text = fmt_stirrup(d)
    rest = s[:m.start()] + " " + s[m.end():]
    return d, rest


def fmt_stirrup(st: Optional[Dict[str, Any]]) -> str:
    if not st:
        return ""
    out = f"Φ{st['dia']}@{st['p']}"
    if st.get("s"):
        out += f"/{st['s']}"
    if st.get("legs"):
        out += f"({st['legs']})"
    return out


def _parse_beam_segment(seg: str, section_mode: bool = False) -> Dict[str, Any]:
    """解析一条梁标注片段：编号、截面、箍筋、上部/下部纵筋、腰筋。"""
    m_label = _BEAM_LABEL_RE.search(seg)
    label = m_label.group(0) if m_label else ""
    s = seg

    dim = None
    dim_str = ""
    m_dim = _DIM_RE.search(s)
    if m_dim:
        dim = (int(m_dim.group(1)), int(m_dim.group(2)))
        dim_str = f"{dim[0]}×{dim[1]}"
        s = s[:m_dim.start()] + " " + s[m_dim.end():]

    stirrup = None
    sides: List[Tuple[int, int, str]] = []
    for m in _SIDE_RE.finditer(s):
        sides.append((int(m.group(2)), int(m.group(3)), m.group(1).upper()))
    side_bars = _norm_bars((c, d) for c, d, _g in sides)
    side_typed = tuple(sorted(set((g, c, d) for c, d, g in sides)))
    side_text = "+".join(f"{g}{c}Φ{d}" for c, d, g in sides)
    s_no_side = _SIDE_RE.sub(" ", s)

    stirrup, s_no_side = _parse_stirrup(s_no_side)

    # 去掉含 Φ 的括号内容（架立筋，如 2Φ25+(2Φ12)）
    bar_src = re.sub(r"\([^()]*Φ[^()]*\)", " ", s_no_side)
    groups: List[Tuple[int, Tuple[Tuple[int, int], ...]]] = []
    for m in _BAR_GROUP_RE.finditer(bar_src):
        pairs = [(int(m.group(1)), int(m.group(2)))]
        if m.group(3) and m.group(4):
            pairs.append((int(m.group(3)), int(m.group(4))))
        groups.append((m.start(), _norm_bars(pairs)))

    top_pairs: List[Tuple[int, int]] = []
    bottom_pairs: List[Tuple[int, int]] = []
    loose: List[Tuple[int, int]] = []
    up_m = _UP_RE.search(bar_src)
    dn_m = _DOWN_RE.search(bar_src)
    up_i = up_m.start() if up_m else -1
    dn_i = dn_m.start() if dn_m else -1
    semi = bar_src.find(";")

    for pos, bars in groups:
        if up_i != -1 or dn_i != -1:
            if up_i != -1 and pos >= up_i and (dn_i == -1 or pos < dn_i):
                top_pairs.extend(bars)
            elif dn_i != -1 and pos >= dn_i:
                bottom_pairs.extend(bars)
            else:
                loose.extend(bars)
        elif semi != -1:
            if pos < semi:
                top_pairs.extend(bars)
            else:
                bottom_pairs.extend(bars)
        else:
            loose.extend(bars)

    return {
        "label": label,
        "base": _beam_base(label) if label else "",
        "dim": dim,
        "dim_str": dim_str,
        "stirrup": stirrup,
        "top": _norm_bars(top_pairs),
        "bottom": _norm_bars(bottom_pairs),
        "side": side_bars,
        "side_typed": side_typed,
        "side_text": side_text,
        "loose": _norm_bars(loose),
        "groups_raw": [g for _, g in groups],
    }


def _looks_like_beam_annotation(txt: str) -> bool:
    if not txt:
        return False
    return bool(re.search(
        r"@|Φ\s*\d|(?<![A-Za-z])[GN]\s*\d+\s*Φ|上部|下部|上排|下排|面筋|底筋|顶筋|"
        r"^\d{2,4}\s*[×xX*]\s*\d{2,4}$", txt))


def _merge_beam(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    if not dst.get("dim") and src.get("dim"):
        dst["dim"], dst["dim_str"] = src["dim"], src["dim_str"]
    if not dst.get("stirrup") and src.get("stirrup"):
        dst["stirrup"] = src["stirrup"]
    if not dst.get("top") and src.get("top"):
        dst["top"] = src["top"]
    if not dst.get("bottom") and src.get("bottom"):
        dst["bottom"] = src["bottom"]
    if not dst.get("side") and src.get("side"):
        dst["side"], dst["side_text"] = src["side"], src["side_text"]
        dst["side_typed"] = src.get("side_typed") or tuple()
    if src.get("loose"):
        dst["loose"] = _norm_bars(list(dst.get("loose") or []) + list(src["loose"]))
        for y, bars in src.get("loose_pos") or []:
            dst.setdefault("loose_pos", []).append((y, bars))


def parse_beams(sheet: Dict[str, Any], section_mode: bool = False) -> Dict[str, Dict[str, Any]]:
    """解析一张图上的所有梁标注 → {base: beam}。

    真实图纸里一根梁的集中标注常被拆成多行 TEXT（编号+截面 / 箍筋 / 纵筋 / 腰筋），
    且 DXF 实体创建顺序不一定连续。这里优先按“空间最近”把注记归属到梁编号：
    标注文字通常位于梁编号正下方或同一行右侧；若坐标全为 0（纯文本输入）则退回顺序归属。
    """
    texts = _sheet_texts(sheet)
    beams: Dict[str, Dict[str, Any]] = {}
    label_spots: List[Tuple[float, float, str]] = []   # (x, y, base)
    annotations: List[Tuple[float, float, str, int]] = []  # (x, y, text, order)

    def add_label_parsed(parsed: Dict[str, Any], x: float, y: float) -> None:
        base = parsed.get("base") or ""
        if not base:
            return
        if base not in beams:
            parsed["loose_pos"] = []
            beams[base] = parsed
        else:
            _merge_beam(beams[base], parsed)
        label_spots.append((x, y, base))
        if section_mode and parsed.get("loose"):
            beams[base].setdefault("loose_pos", []).append((y, parsed["loose"]))

    def add_annotation_parsed(parsed: Dict[str, Any], base: str, x: float, y: float) -> None:
        if base not in beams:
            return
        _merge_beam(beams[base], parsed)
        if section_mode and parsed.get("loose"):
            beams[base].setdefault("loose_pos", []).append((y, parsed["loose"]))

    for order, t in enumerate(texts):
        raw = t["text"]
        txt = _rebar_clean(raw)
        if not txt:
            continue
        x, y = float(t.get("x") or 0.0), float(t.get("y") or 0.0)
        matches = list(_BEAM_LABEL_RE.finditer(txt))
        if matches:
            for i, m in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(txt)
                seg = txt[m.start():end]
                parsed = _parse_beam_segment(seg, section_mode=section_mode)
                add_label_parsed(parsed, x, y)
            continue
        if _looks_like_beam_annotation(txt):
            annotations.append((x, y, txt, order))

    if not beams:
        return {}

    has_coords = any(abs(x) > 1e-6 or abs(y) > 1e-6 for x, y, _b in label_spots) or any(
        abs(x) > 1e-6 or abs(y) > 1e-6 for x, y, _t, _o in annotations)

    if not has_coords:
        # 纯文本 / 无坐标：按文字出现顺序归属到最近的梁编号（旧行为，兜底）
        current: Optional[str] = None
        for order, t in enumerate(texts):
            txt = _rebar_clean(t["text"])
            if not txt:
                continue
            matches = list(_BEAM_LABEL_RE.finditer(txt))
            if matches:
                last_base = ""
                for i, m in enumerate(matches):
                    end = matches[i + 1].start() if i + 1 < len(matches) else len(txt)
                    parsed = _parse_beam_segment(txt[m.start():end], section_mode=section_mode)
                    if parsed.get("base"):
                        last_base = parsed["base"]
                current = last_base or current
                continue
            if current and _looks_like_beam_annotation(txt):
                parsed = _parse_beam_segment(txt, section_mode=section_mode)
                add_annotation_parsed(parsed, current, 0.0, 0.0)
            else:
                current = None
    else:
        # 标注间距 → 关联半径（同一张图上梁编号间距的中位数 × 0.75，最小 6000 图纸单位）
        xs = sorted({(round(x, 1), round(y, 1), b) for x, y, b in label_spots})
        nearest_dists: List[float] = []
        for i, (x1, y1, _b1) in enumerate(xs):
            others = [(x2, y2) for j, (x2, y2, _b2) in enumerate(xs) if j != i]
            if others:
                nearest_dists.append(min(math.hypot(x1 - x2, y1 - y2) for x2, y2 in others))
        nearest_dists.sort()
        spacing = nearest_dists[len(nearest_dists) // 2] if nearest_dists else 0.0
        radius = max(6000.0, spacing * 0.75) if spacing else 15000.0

        for x, y, txt, _order in annotations:
            best = None
            best_score = None
            for lx, ly, base in label_spots:
                dx, dy = x - lx, y - ly
                # 注记一般在梁编号下方或同行右侧：编号在注记下方时加罚，避免串到下一排梁
                penalty = 0.8 * abs(dy) if ly < y - 1e-6 else 0.0
                score = math.hypot(dx, dy) + penalty
                if best_score is None or score < best_score:
                    best_score, best = score, (lx, ly, base)
            if best is None:
                continue
            lx, ly, base = best
            if best_score is not None and best_score > max(radius, 0.0) * 1.6:
                continue  # 离所有梁编号都太远，视为无关说明文字
            parsed = _parse_beam_segment(txt, section_mode=section_mode)
            add_annotation_parsed(parsed, base, x, y)

    # 剖面模式：若纵筋没有“上部/下部”文字，按图面 y 坐标高者为上部、低者为下部
    if section_mode:
        for b in beams.values():
            has_top, has_bottom = bool(b.get("top")), bool(b.get("bottom"))
            if has_top and has_bottom:
                continue
            pos = b.get("loose_pos") or []
            if not pos:
                continue
            # 按 y 排序（低 → 高）
            pos_sorted = sorted(pos, key=lambda p: p[0])
            if not has_top and not has_bottom:
                ys = sorted({round(y, 2) for y, _ in pos_sorted})
                if len(ys) >= 2:
                    top = _norm_bars([bar for y, bars in pos_sorted if round(y, 2) == ys[-1] for bar in bars])
                    bottom = _norm_bars([bar for y, bars in pos_sorted if round(y, 2) == ys[0] for bar in bars])
                    b["top"], b["bottom"] = top, bottom
                    b["top_bottom_basis"] = "按图面纵向位置（高处为上部、低处为下部）"
                elif len(pos_sorted) == 1:
                    b["loose"] = pos_sorted[0][1]
            elif has_top and not has_bottom:
                b["bottom"] = _norm_bars(pos_sorted[0][1])
                b["top_bottom_basis"] = "上部筋按文字，下部筋按图面较低位置推断"
            elif has_bottom and not has_top:
                b["top"] = _norm_bars(pos_sorted[-1][1])
                b["top_bottom_basis"] = "下部筋按文字，上部筋按图面较高位置推断"
    return beams


# ---------------------------------------------------------------------------
# 四、剖面图 ↔ 配筋图 对比
# ---------------------------------------------------------------------------

def compare_stirrup(sec: Dict[str, Any], plan: Dict[str, Any]) -> Tuple[bool, str]:
    if sec["dia"] != plan["dia"] or sec["p"] != plan["p"]:
        return False, ""
    s1, s2 = sec.get("s"), plan.get("s")
    if s1 != s2:
        # @100 与 @100/100 等价；一方缺失第二间距且与第一间距相同则视为一致
        a = s1 if s1 is not None else sec["p"]
        b = s2 if s2 is not None else plan["p"]
        if a != b:
            return False, ""
    note = ""
    if sec.get("legs") and plan.get("legs"):
        if sec["legs"] != plan["legs"]:
            return False, ""
    elif sec.get("legs") != plan.get("legs"):
        note = "一方未标注肢数，按直径与间距核对一致"
    return True, note


def compare_beams(sec: Dict[str, Any], plan: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    """返回 (status, items)。status: pass / mismatch / unverified

    - 任一项明确不一致 → mismatch
    - 四项核心（截面、箍筋、上部纵筋、下部纵筋）全部双方有值且一致 → pass
      （侧面筋 G/N 仅一方标注时记为“待确认”，不推翻核心项结论）
    - 其余情况（核心项缺失或全部未标注）→ unverified，不冒充“一致”
    """
    items: List[Dict[str, Any]] = []

    if sec.get("dim") and plan.get("dim"):
        ok = sec["dim"] == plan["dim"]
        items.append({"item": "截面尺寸", "section": sec["dim_str"], "plan": plan["dim_str"], "ok": ok})
    elif sec.get("dim") or plan.get("dim"):
        items.append({"item": "截面尺寸", "section": sec.get("dim_str") or "未标注",
                      "plan": plan.get("dim_str") or "未标注", "ok": None})

    if sec.get("stirrup") and plan.get("stirrup"):
        ok, note = compare_stirrup(sec["stirrup"], plan["stirrup"])
        item = {"item": "箍筋", "section": fmt_stirrup(sec["stirrup"]),
                "plan": fmt_stirrup(plan["stirrup"]), "ok": ok}
        if note:
            item["note"] = note
        items.append(item)
    elif sec.get("stirrup") or plan.get("stirrup"):
        items.append({"item": "箍筋", "section": fmt_stirrup(sec.get("stirrup")) or "未标注",
                      "plan": fmt_stirrup(plan.get("stirrup")) or "未标注", "ok": None})

    for key, name in (("top", "上部纵筋"), ("bottom", "下部纵筋")):
        sv, pv = sec.get(key) or (), plan.get(key) or ()
        if sv and pv:
            items.append({"item": name, "section": _fmt_bars(sv), "plan": _fmt_bars(pv),
                          "ok": tuple(sv) == tuple(pv)})
        elif sv or pv:
            items.append({"item": name, "section": _fmt_bars(sv) or "未标注",
                          "plan": _fmt_bars(pv) or "未标注", "ok": None})

    s_side = sec.get("side_typed") or tuple()
    p_side = plan.get("side_typed") or tuple()
    if s_side and p_side:
        items.append({"item": "侧面筋(G/N)", "section": sec.get("side_text") or _fmt_bars(sec.get("side")),
                      "plan": plan.get("side_text") or _fmt_bars(plan.get("side")),
                      "ok": tuple(sorted(s_side)) == tuple(sorted(p_side))})
    elif s_side or p_side:
        items.append({"item": "侧面筋(G/N)",
                      "section": sec.get("side_text") or _fmt_bars(sec.get("side")) or "未标注",
                      "plan": plan.get("side_text") or _fmt_bars(plan.get("side")) or "未标注",
                      "ok": None})

    if any(it["ok"] is False for it in items):
        return "mismatch", items
    core_names = ("截面尺寸", "箍筋", "上部纵筋", "下部纵筋")
    core = [it for it in items if it["item"] in core_names]
    core_ok = len({it["item"] for it in core}) == len(core_names) and all(it["ok"] is True for it in core)
    if core_ok:
        return "pass", items
    return "unverified", items


def _item_text(it: Dict[str, Any]) -> str:
    mark = {True: "✓", False: "✗", None: "—"}[it["ok"]]
    if it["ok"] is None:
        return f"{it['item']}（剖面 {it['section']} / 配筋图 {it['plan']}，一方未标注）{mark}"
    if it["ok"]:
        extra = f"（{it['note']}）" if it.get("note") else ""
        return f"{it['item']} {it['section']}✓{extra}"
    return f"{it['item']}：剖面 {it['section']} ≠ 配筋图 {it['plan']} {mark}"


# ---------------------------------------------------------------------------
# 五、总入口
# ---------------------------------------------------------------------------

def analyze_relations(sheets: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """输入全部图纸（含 texts），返回 links / missing / consistency / summary。"""
    sheets = list(sheets)
    by_id = {int(s.get("sheet_id", 0)): s for s in sheets}
    texts_by_id = {sid: _sheet_texts(s) for sid, s in by_id.items()}
    codes_by_id = {sid: extract_codes(texts_by_id[sid]) for sid in by_id}

    links: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []
    checks: List[Dict[str, Any]] = []

    def add_link(etype: str, src: Dict[str, Any], dst: Dict[str, Any], status: str,
                 confidence: float, keys: Sequence[str], evidence: Sequence[str]) -> None:
        sid, tid = int(src["sheet_id"]), int(dst["sheet_id"])
        for l in links:
            if l["type"] == etype and l["from_sheet"] == sid and l["to_sheet"] == tid:
                return
        links.append({
            "link_id": "",
            "type": etype,
            "from_sheet": sid,
            "to_sheet": tid,
            "from_title": src.get("title") or src.get("drawing_type") or "",
            "to_title": dst.get("title") or dst.get("drawing_type") or "",
            "status": status,
            "confidence": round(max(0.3, min(confidence, 0.98)), 2),
            "keys": list(keys),
            "evidence": list(evidence),
        })

    # ------------------------------------------------------------ 图号引用
    dwgno_map: Dict[str, List[Dict[str, Any]]] = {}
    for sid, s in by_id.items():
        no = norm_dwgno(str(s.get("drawing_no") or ""))
        if no:
            dwgno_map.setdefault(no, []).append(s)

    for sid, s in by_id.items():
        for raw, key in extract_drawing_refs(texts_by_id[sid]):
            all_targets = [t for t in dwgno_map.get(key, []) if int(t["sheet_id"]) != sid]
            targets = [t for t in all_targets if _building_compatible(s, t)]
            if not targets:
                reason = "整套图纸中未找到图号为“" + raw + "”的图纸"
                if all_targets:
                    others = "、".join(sorted({str(t.get("building") or "") for t in all_targets if t.get("building")}))
                    if others:
                        reason = f"图号“{raw}”只出现在其他楼栋（{others}），本楼栋没有对应图纸"
                missing.append({
                    "type": "drawing_ref_missing", "severity": "warn", "sheet_id": sid,
                    "expected": raw,
                    "evidence": f"“{_label(s)}”提到“详见/参见 {raw}”，但{reason}",
                })
                continue
            for tgt in targets:
                conf = 0.90
                ev = [f"“{_label(s)}”文字引用图号“{raw}”",
                      f"“{_label(tgt)}”图号={tgt.get('drawing_no')}"]
                if _floor_compatible(s, tgt):
                    conf += 0.03
                else:
                    conf -= 0.10
                    ev.append(f"楼层不同：{s.get('floor')} / {tgt.get('floor')}，需人工确认该索引是否跨层通用")
                add_link("drawing_ref", s, tgt, "linked", conf, [raw], ev)

    # ------------------------------------------------------------ 大样索引
    detail_ids: Dict[int, Dict[str, str]] = {}
    for sid, s in by_id.items():
        if not is_detail_sheet(s):
            continue
        ids: Dict[str, str] = {}
        title_texts = [{"text": str(s.get("title") or "")}] + texts_by_id[sid][:30]
        for key, hit in extract_detail_refs(title_texts):
            ids[key] = hit
        if ids:
            detail_ids[sid] = ids

    for sid, s in by_id.items():
        if is_detail_sheet(s):
            continue
        for key, hit in extract_detail_refs(texts_by_id[sid]):
            matched = [(tid, s2) for tid, s2 in by_id.items()
                       if tid != sid and tid in detail_ids and key in detail_ids[tid]
                       and _building_compatible(s, s2)]
            if not matched:
                continue
            matched.sort(key=lambda kv: (0 if _floor_compatible(s, kv[1]) else 1,
                                         0 if _building_compatible(s, kv[1]) else 1))
            for tid, tgt in matched[:2]:
                conf = 0.82 + (0.05 if _floor_compatible(s, tgt) else 0.0)
                ev = [f"“{_label(s)}”出现大样/详图索引“{key}”（原文：{hit}）",
                      f"“{_label(tgt)}”图名含大样索引“{key}”"]
                if not _floor_compatible(s, tgt):
                    ev.append("楼层不同，需人工确认是否同层大样")
                    conf -= 0.15
                add_link("detail_index", s, tgt, "linked", conf, [f"索引{key}"], ev)

    # ------------------------------------------------------------ 大样关键词（建筑类大样）
    for sid, s in by_id.items():
        if not is_detail_sheet(s) or is_install_detail_sheet(s):
            continue
        kws = detail_keywords(str(s.get("title") or "") + " " + str(s.get("drawing_type") or ""))
        if not kws:
            continue
        cands: List[Tuple[float, int, Dict[str, Any], str]] = []
        for tid, t in by_id.items():
            if tid == sid or is_detail_sheet(t) or is_system_sheet(t) or is_section_sheet(t):
                continue
            title_blob = compact(str(t.get("title") or "") + " " + str(t.get("drawing_type") or ""))
            # 大样关键词只指向平面类图纸，不指向梁/板配筋图、平法施工图、说明等
            if re.search(r"配筋图|平法|配筋|施工图", title_blob) and "平面图" not in title_blob:
                continue
            if re.search(r"总说明|设计说明|门窗表|做法表|装修表", title_blob):
                continue
            hay = compact(" ".join(x["text"] for x in texts_by_id[tid]) + " " + str(t.get("title") or ""))
            kw_hit = next((k for k in kws if k and k in hay), None)
            if not kw_hit:
                continue
            # 已经通过图号引用建立过关联的，不再重复加关键词链接
            if any(l["type"] == "drawing_ref" and {l["from_sheet"], l["to_sheet"]} == {sid, tid} for l in links):
                continue
            if not _building_compatible(s, t):
                continue
            same_floor = _floor_key(s) == _floor_key(t) and _floor_key(s) not in ("未识别", "通用")
            if not (_floor_compatible(s, t) or same_floor):
                continue
            conf = 0.70 + (0.10 if same_floor else 0.0) + (0.05 if s.get("discipline") == t.get("discipline") else 0.0)
            cands.append((conf, tid, t, kw_hit))
        cands.sort(key=lambda x: x[0], reverse=True)
        detail_floor_loose = _floor_key(s) in ("未识别", "通用", "unknown", "")
        limit = 6 if detail_floor_loose else 2
        for conf, tid, t, kw_hit in cands[:limit]:
            ev = [f"大样图“{_label(s)}”关键词“{kw_hit}”",
                  f"“{_label(t)}”文字/图名中出现“{kw_hit}”"]
            if _floor_compatible(s, t):
                ev.append(f"楼层：{s.get('floor')} / {t.get('floor')}")
            if _floor_key(s) in ("未识别", "通用", "unknown", ""):
                ev.append("大样图未注明具体楼层，按同楼栋关键词关联，需人工确认适用楼层")
            add_link("detail_keyword", s, t, "linked", conf, [kw_hit], ev)

    # ------------------------------------------------------------ 安装大样图 ↔ 安装平面图
    install_details = [s for s in by_id.values() if is_install_detail_sheet(s)]
    mep_plan_sheets = [s for s in by_id.values() if is_install_plan_sheet(s)]
    ILOOSE = {"未识别", "通用", "unknown", ""}

    for d in install_details:
        did = int(d["sheet_id"])
        disc = str(d.get("discipline") or "")
        d_kws = detail_keywords(str(d.get("title") or "") + " " + str(d.get("drawing_type") or ""))
        d_subs = install_subsystems(d)
        d_codes = codes_by_id[did]
        cands: List[Tuple[float, int, Dict[str, Any], List[str], List[str]]] = []
        for p in mep_plan_sheets:
            pid = int(p["sheet_id"])
            if pid == did or str(p.get("discipline") or "") != disc:
                continue
            if not _building_compatible(d, p) or not _floor_compatible(d, p):
                continue
            p_codes = codes_by_id[pid]
            shared = sorted(set(d_codes) & set(p_codes))
            p_blob = compact(
                " ".join(x["text"] for x in texts_by_id[pid]) + " " +
                str(p.get("title") or "") + " " + str(p.get("drawing_type") or "")
            )
            kw_hit = next((k for k in d_kws if k and k in p_blob), None)
            sub_overlap = subsystem_overlap(d, p)
            same_floor = (_floor_key(d) == _floor_key(p) and _floor_key(p) not in ILOOSE)
            if not shared and not kw_hit and not (sub_overlap and same_floor):
                continue
            # 大样图未注明楼层时，只有立管编号不足以跨层关联（各层都有），必须命中大样关键词或共享设备/回路编号
            if not kw_hit and not same_floor and not any(is_equipment_code(c) for c in shared):
                continue
            if d_subs and install_subsystems(p) and not sub_overlap and not shared:
                continue
            conf = 0.68
            keys: List[str] = []
            ev: List[str] = [f"安装专业：{disc}（大样图 ↔ 平面图）"]
            if shared:
                conf = 0.84 + 0.04 * min(len(shared), 3) + (0.03 if same_floor else 0.0)
                keys = shared
                ev.append(f"大样图与平面图出现共同编号：{'、'.join(shared)}")
            elif kw_hit:
                conf = 0.74 + (0.08 if same_floor else 0.0)
                keys = [kw_hit]
                ev.append(f"大样图“{_label(d)}”关键词“{kw_hit}”")
                ev.append(f"“{_label(p)}”文字/图名中出现“{kw_hit}”")
            else:
                conf = 0.68 + (0.05 if same_floor else 0.0)
                keys = [f"子系统:{'/'.join(sub_overlap)}"]
                ev.append(f"同专业同子系统（{'、'.join(sub_overlap)}）且同层，但未发现共同编号/大样关键词")
            if sub_overlap:
                ev.append(f"子系统：{'、'.join(sub_overlap)}")
            elif d_subs:
                ev.append(f"大样图子系统：{'、'.join(d_subs)}")
            if same_floor:
                ev.append(f"楼层一致：{p.get('floor')}")
            elif _floor_key(d) in ILOOSE:
                ev.append(f"大样图未注明楼层（{d.get('floor')}），按同楼栋同专业平面图关联，需人工确认适用楼层")
                conf -= 0.03
            elif _floor_key(p) in ILOOSE:
                ev.append(f"平面图未注明楼层（{p.get('floor')}），需人工确认")
                conf -= 0.03
            cands.append((conf, pid, p, keys, ev))
        if not cands:
            missing.append({
                "type": "install_plan_missing", "severity": "warn", "sheet_id": did,
                "expected": f"{disc}平面图",
                "evidence": f"“{_label(d)}”是{disc}安装大样图，但未找到同楼栋、楼层/子系统匹配的{disc}平面图",
            })
            continue
        cands.sort(key=lambda x: (-x[0], x[1]))
        limit = 8 if _floor_key(d) in ILOOSE else 4
        for conf, pid, p, keys, ev in cands[:limit]:
            add_link("install_detail_plan", d, p, "linked", conf, keys, ev)

    # ------------------------------------------------------------ 系统图 ↔ 平面图
    system_sheets = [s for s in by_id.values() if is_system_sheet(s)]
    plan_sheets = [s for s in by_id.values() if is_plan_sheet(s)]

    for sys_s in system_sheets:
        disc = sys_s.get("discipline")
        all_plans = [p for p in plan_sheets
                     if p.get("discipline") == disc and _building_compatible(sys_s, p)
                     and _floor_compatible(sys_s, p)]
        if not all_plans:
            missing.append({
                "type": "system_plan_missing", "severity": "warn", "sheet_id": int(sys_s["sheet_id"]),
                "expected": f"{disc}平面图",
                "evidence": f"“{_label(sys_s)}”是{disc}系统图，但整套图纸中未找到同专业平面图",
            })
            continue
        sys_codes = codes_by_id[int(sys_s["sheet_id"])]
        sys_subs = install_subsystems(sys_s)
        linked_any = False
        weak_cands: List[Tuple[float, Dict[str, Any]]] = []
        for p in all_plans:
            pid = int(p["sheet_id"])
            plan_codes = codes_by_id[pid]
            shared = sorted(set(sys_codes) & set(plan_codes))
            same_floor = _floor_key(sys_s) == _floor_key(p) and _floor_key(p) not in ("未识别", "通用")
            sub_overlap = subsystem_overlap(sys_s, p)
            if shared:
                conf = 0.80 + 0.05 * min(len(shared), 3) + (0.05 if same_floor else 0.0)
                ev = [f"同专业：{disc}（系统图 ↔ 平面图）",
                      f"系统图与平面图出现共同编号：{'、'.join(shared)}"]
                if sub_overlap:
                    ev.append(f"所属子系统：{'、'.join(sub_overlap)}")
                if same_floor:
                    ev.append(f"楼层一致：{p.get('floor')}")
                elif _floor_compatible(sys_s, p):
                    ev.append(f"系统图楼层={sys_s.get('floor')}，平面图楼层={p.get('floor')}（系统图跨层，兼容）")
                add_link("system_plan", sys_s, p, "linked", conf, shared, ev)
                linked_any = True
            elif _floor_compatible(sys_s, p) and subsystems_compatible(sys_s, p):
                conf = 0.55 + (0.08 if same_floor else 0.0)
                weak_cands.append((conf, p))
        if not linked_any and weak_cands:
            weak_cands.sort(key=lambda x: x[0], reverse=True)
            conf, p = weak_cands[0]
            sub_overlap = subsystem_overlap(sys_s, p)
            ev = [f"同专业：{disc}（系统图 ↔ 平面图）",
                  f"楼层：系统图={sys_s.get('floor')} / 平面图={p.get('floor')}",
                  "未发现共同的立管/回路/设备编号，只能按同专业+楼层做弱关联，需人工核对"]
            if sys_subs or install_subsystems(p):
                ev.append(f"子系统：系统图={'/'.join(sys_subs) or '通用'}，平面图={'/'.join(install_subsystems(p)) or '通用'}")
            add_link("system_plan", sys_s, p, "weak", conf, [], ev)

    # 平面图有、系统图无 → info 级缺口提示（仅限水/电/暖通三个出系统图的专业）
    for p in plan_sheets:
        disc = p.get("discipline")
        if disc not in ("给排水", "电气", "暖通"):
            continue
        if not any(s.get("discipline") == disc for s in system_sheets):
            missing.append({
                "type": "system_missing", "severity": "info", "sheet_id": int(p["sheet_id"]),
                "expected": f"{disc}系统图",
                "evidence": f"“{_label(p)}”为{disc}平面图，但整套图纸中未找到{disc}系统图/原理图",
            })

    # ------------------------------------------------------------ 系统图 ↔ 安装大样图
    for sys_s in system_sheets:
        disc = str(sys_s.get("discipline") or "")
        if disc not in INSTALL_DISCIPLINES:
            continue
        sid = int(sys_s["sheet_id"])
        sys_codes = codes_by_id[sid]
        sys_subs = install_subsystems(sys_s)
        cands: List[Tuple[float, str, Dict[str, Any], List[str], List[str]]] = []
        for d in install_details:
            did = int(d["sheet_id"])
            if str(d.get("discipline") or "") != disc:
                continue
            if not _building_compatible(sys_s, d) or not _floor_compatible(sys_s, d):
                continue
            d_subs = install_subsystems(d)
            d_codes = codes_by_id[did]
            shared = sorted(set(sys_codes) & set(d_codes))
            sub_overlap = [x for x in sys_subs if x in d_subs]
            if not shared and sys_subs and d_subs and not sub_overlap:
                continue
            same_floor = (_floor_key(sys_s) == _floor_key(d) and _floor_key(d) not in ILOOSE)
            if shared:
                status = "linked"
                conf = 0.82 + 0.04 * min(len(shared), 3) + (0.03 if same_floor else 0.0)
                keys = shared
                ev = [f"同专业：{disc}（系统图 ↔ 安装大样图）",
                      f"系统图与大样图出现共同编号：{'、'.join(shared)}"]
            elif sub_overlap:
                status = "linked"
                conf = 0.72 + (0.03 if same_floor else 0.0)
                keys = [f"子系统:{'/'.join(sub_overlap)}"]
                ev = [f"同专业：{disc}（系统图 ↔ 安装大样图）",
                      f"同属子系统：{'、'.join(sub_overlap)}",
                      "系统图与大样图未发现共同编号，按同专业同子系统关联，需人工核对"]
            elif not sys_subs:
                status = "weak"
                conf = 0.55 + (0.05 if same_floor else 0.0)
                keys = []
                ev = [f"同专业：{disc}（系统图 ↔ 安装大样图）",
                      "系统图未注明具体子系统，大样图也未发现共同编号，只能按同专业做弱关联，需人工核对"]
            else:
                continue
            if sub_overlap and shared:
                ev.append(f"所属子系统：{'、'.join(sub_overlap)}")
            elif d_subs:
                ev.append(f"大样图子系统：{'、'.join(d_subs)}")
            if _floor_key(sys_s) in ("通用", "未识别", "unknown", ""):
                ev.append(f"系统图楼层={sys_s.get('floor')}（跨层），大样图楼层={d.get('floor')}")
            elif _floor_compatible(sys_s, d):
                ev.append(f"楼层：系统图={sys_s.get('floor')} / 大样图={d.get('floor')}")
            if _floor_key(d) in ILOOSE and _floor_key(sys_s) not in ("通用",):
                ev.append("大样图未注明具体楼层，需人工确认适用楼层")
            cands.append((conf, status, d, keys, ev))
        cands.sort(key=lambda x: (-x[0], int(x[2]["sheet_id"])))
        for conf, status, d, keys, ev in cands[:12]:
            add_link("system_detail", sys_s, d, status, conf, keys, ev)

    # ------------------------------------------------------------ 剖切索引 ↔ 剖面图
    section_sheets = [s for s in by_id.values() if is_section_sheet(s)]
    sec_index: Dict[int, List[str]] = {}
    for sec in section_sheets:
        idxs = extract_cut_indices([{"text": str(sec.get("title") or "")}])
        if not idxs:
            idxs = extract_cut_indices(texts_by_id[int(sec["sheet_id"])])
        sec_index[int(sec["sheet_id"])] = idxs

    plan_cuts: Dict[int, List[str]] = {}
    for p in plan_sheets:
        cuts = extract_cut_indices(texts_by_id[int(p["sheet_id"])])
        if cuts:
            plan_cuts[int(p["sheet_id"])] = cuts

    cut_pairs: List[Tuple[int, int, str]] = []  # (plan_id, section_id, idx)
    floor_loose_keys = {"未识别", "通用", "unknown", ""}
    for pid, cuts in plan_cuts.items():
        plan_s = by_id[pid]
        for idx in cuts:
            all_targets = [sec for sec in section_sheets if idx in sec_index.get(int(sec["sheet_id"]), [])]
            targets = [sec for sec in all_targets if _building_compatible(plan_s, sec)]

            # 同层优先：有“明确的同层剖面”时，不再把其他楼层的同名剖面拉进来
            if _floor_key(plan_s) not in floor_loose_keys:
                exact = [sec for sec in targets
                         if _floor_key(sec) not in floor_loose_keys and _floor_key(sec) == _floor_key(plan_s)]
                loose_floor = [sec for sec in targets if _floor_key(sec) in floor_loose_keys]
                chosen = exact if exact else loose_floor
            else:
                chosen = targets

            if not chosen:
                if all_targets:
                    other_floor = sorted({str(sec.get("floor") or "未识别") for sec in targets})
                    if targets:
                        ev = (f"“{_label(plan_s)}”出现剖切符号/剖面索引“{idx}”，"
                              f"但本层（{plan_s.get('floor')}）没有对应剖面图，仅其他楼层（{'、'.join(other_floor)}）存在同名剖面")
                    else:
                        other_bld = sorted({str(sec.get("building") or "") for sec in all_targets if sec.get("building")})
                        ev = (f"“{_label(plan_s)}”出现剖切符号/剖面索引“{idx}”，"
                              f"但本楼栋没有对应剖面图" + (f"（仅其他楼栋 {'、'.join(other_bld)} 存在）" if other_bld else ""))
                else:
                    ev = (f"“{_label(plan_s)}”出现剖切符号/剖面索引“{idx}”，"
                          f"但整套图纸中未找到标题或索引含“{idx}”的剖面图")
                missing.append({
                    "type": "section_missing", "severity": "warn", "sheet_id": pid,
                    "expected": f"{idx} 剖面图",
                    "evidence": ev,
                })
                continue

            for sec in sorted(chosen, key=lambda s: (0 if _floor_compatible(plan_s, s) else 1,
                                                     0 if _building_compatible(plan_s, s) else 1)):
                sid = int(sec["sheet_id"])
                conf = 0.85
                ev = [f"“{_label(plan_s)}”出现剖切索引“{idx}”",
                      f"“{_label(sec)}”标题/索引含“{idx}”"]
                if _floor_compatible(plan_s, sec):
                    conf += 0.05
                    ev.append(f"楼层：{plan_s.get('floor')} / {sec.get('floor')}（兼容）")
                else:
                    conf -= 0.15
                    ev.append(f"楼层不一致：{plan_s.get('floor')} vs {sec.get('floor')}，需人工确认")
                add_link("section_cut", plan_s, sec, "linked", conf, [idx], ev)
                cut_pairs.append((pid, sid, idx))

    for sec in section_sheets:
        sid = int(sec["sheet_id"])
        idxs = sec_index.get(sid) or []
        if not idxs:
            missing.append({
                "type": "section_index_missing", "severity": "info", "sheet_id": sid,
                "expected": "剖面索引（如 1-1）",
                "evidence": f"“{_label(sec)}”图名及图中未发现 1-1 / A-A 形式的剖面索引，无法与平面图自动对应",
            })
            continue
        for idx in idxs:
            if not any(idx in cuts for cuts in plan_cuts.values()):
                missing.append({
                    "type": "section_origin_missing", "severity": "warn", "sheet_id": sid,
                    "expected": f"标注剖切索引 {idx} 的平面图/配筋图",
                    "evidence": f"“{_label(sec)}”索引为“{idx}”，但整套图纸中没有平面图或配筋图标注该剖切索引",
                })

    # ------------------------------------------------------------ 剖面图 ↔ 配筋图一致性
    beam_plans: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for sid, s in by_id.items():
        if is_section_sheet(s) or is_detail_sheet(s) or is_system_sheet(s):
            continue
        beams = parse_beams(s, section_mode=False)
        if beams:
            beam_plans[sid] = beams

    sec_beams: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for sec in section_sheets:
        sid = int(sec["sheet_id"])
        bm = parse_beams(sec, section_mode=True)
        if bm:
            sec_beams[sid] = bm

    check_seq = 0
    for sec in section_sheets:
        sid = int(sec["sheet_id"])
        sbeams = sec_beams.get(sid)
        if not sbeams:
            continue
        # 候选配筋图：优先取“剖切索引对应”的剖面出处；否则同层推断
        candidates: List[Tuple[int, str]] = []
        for pid, psid, idx in cut_pairs:
            if psid == sid and pid in beam_plans and pid not in [c[0] for c in candidates]:
                candidates.append((pid, f"剖切索引 {idx} 对应"))
        if not candidates:
            for pid, pbeams in beam_plans.items():
                if _floor_key(by_id[pid]) == _floor_key(sec) and _floor_key(sec) not in ("未识别", "通用") \
                        and _building_compatible(sec, by_id[pid]):
                    candidates.append((pid, "同层推断"))
        if not candidates:
            missing.append({
                "type": "rebar_plan_missing", "severity": "warn", "sheet_id": sid,
                "expected": "同层梁/梁板配筋图",
                "evidence": f"“{_label(sec)}”含梁配筋标注（{'、'.join(sorted(sbeams)[:5])}），"
                            f"但整套图纸中未找到同层梁/梁板配筋图，无法核对配筋是否对应",
            })
            continue

        for pid, basis in candidates:
            pbeams = beam_plans[pid]
            shared = [b for b in sbeams if b in pbeams]
            if not shared:
                if basis.startswith("剖切索引"):
                    check_seq += 1
                    checks.append({
                        "check_id": f"C{check_seq:02d}",
                        "rule": "section_vs_beam_rebar",
                        "section_sheet": sid, "section_title": by_id[sid].get("title") or "",
                        "plan_sheet": pid, "plan_title": by_id[pid].get("title") or "",
                        "beam": "—", "basis": basis,
                        "status": "mismatch",
                        "items": [{"item": "梁编号对应", "section": "、".join(sorted(sbeams)[:6]),
                                   "plan": "、".join(sorted(pbeams)[:6]), "ok": False}],
                        "evidence": [f"按{basis}建立剖面图↔配筋图关系",
                                     f"剖面图标注梁编号：{'、'.join(sorted(sbeams)[:8])}",
                                     f"配筋图梁编号：{'、'.join(sorted(pbeams)[:8])}",
                                     "两者没有共同梁编号，无法核对配筋"],
                    })
                continue

            for base in shared:
                check_seq += 1
                status, items = compare_beams(sbeams[base], pbeams[base])
                ev = [f"剖面图与配筋图共同出现梁编号 {base}（{basis}）"]
                if sbeams[base].get("top_bottom_basis"):
                    ev.append(f"剖面图上下部纵筋判定：{sbeams[base]['top_bottom_basis']}")
                checks.append({
                    "check_id": f"C{check_seq:02d}",
                    "rule": "section_vs_beam_rebar",
                    "section_sheet": sid, "section_title": by_id[sid].get("title") or "",
                    "plan_sheet": pid, "plan_title": by_id[pid].get("title") or "",
                    "beam": base, "basis": basis,
                    "status": status,
                    "items": items,
                    "evidence": ev,
                })

        # 剖面图里出现、但对应配筋图中没有的梁编号
        for pid, basis in candidates:
            if not basis.startswith("剖切索引"):
                continue
            pbeams = beam_plans[pid]
            for base in sbeams:
                if base in pbeams:
                    continue
                check_seq += 1
                checks.append({
                    "check_id": f"C{check_seq:02d}",
                    "rule": "section_vs_beam_rebar",
                    "section_sheet": sid, "section_title": by_id[sid].get("title") or "",
                    "plan_sheet": pid, "plan_title": by_id[pid].get("title") or "",
                    "beam": base, "basis": basis,
                    "status": "mismatch",
                    "items": [{"item": "梁编号存在性", "section": base, "plan": "未找到该梁编号", "ok": False}],
                    "evidence": [f"剖面图标注 {base}，但对应配筋图中未找到该梁编号"],
                })

    # 编号
    for i, l in enumerate(links, start=1):
        l["link_id"] = f"L{i:02d}"

    # 安装专业三图对应链：系统图 ↔ 大样图 ↔ 平面图
    sp_by_plan: Dict[int, List[Dict[str, Any]]] = {}
    dp_by_plan: Dict[int, List[Dict[str, Any]]] = {}
    sd_by_pair: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for l in links:
        if l["type"] == "system_plan":
            sp_by_plan.setdefault(int(l["to_sheet"]), []).append(l)
        elif l["type"] == "install_detail_plan":
            dp_by_plan.setdefault(int(l["to_sheet"]), []).append(l)
        elif l["type"] == "system_detail":
            sd_by_pair[(int(l["from_sheet"]), int(l["to_sheet"]))] = l

    install_chains: List[Dict[str, Any]] = []
    seen_chains = set()
    for pid, spls in sp_by_plan.items():
        for dp in dp_by_plan.get(pid, []):
            for sp in spls:
                sid_sys, did = int(sp["from_sheet"]), int(dp["from_sheet"])
                key = (sid_sys, did, int(pid))
                if key in seen_chains:
                    continue
                seen_chains.add(key)
                sys_s, det_s, plan_s = by_id[sid_sys], by_id[did], by_id[int(pid)]
                disc = str(sys_s.get("discipline") or "")
                if disc not in INSTALL_DISCIPLINES or str(plan_s.get("discipline") or "") != disc:
                    continue
                if str(det_s.get("discipline") or "") != disc:
                    continue
                if not (_building_compatible(sys_s, plan_s) and _building_compatible(det_s, plan_s)
                        and _building_compatible(sys_s, det_s)):
                    continue
                sdl = sd_by_pair.get((sid_sys, did))
                # 系统图与大样图属于互斥子系统（如排水系统图 vs 生活水泵房大样图）时，不因共用一张“给排水”平面图硬凑三角链
                if not sdl and not subsystems_compatible(sys_s, det_s):
                    continue
                all_linked = bool(sdl) and sp["status"] == "linked" and dp["status"] == "linked" \
                    and sdl["status"] == "linked"
                subs = [x for x in install_subsystems(sys_s)
                        if x in install_subsystems(det_s) and x in install_subsystems(plan_s)]
                if not subs:
                    subs = [x for x in install_subsystems(sys_s) if x in install_subsystems(det_s)] \
                        or install_subsystems(sys_s)
                basis = [
                    f"系统图↔平面图：{'、'.join(sp.get('keys') or []) or '同专业弱关联'}",
                    f"大样图↔平面图：{'、'.join(dp.get('keys') or []) or '同专业关联'}",
                    (f"系统图↔大样图：{'、'.join(sdl.get('keys') or []) or '同专业弱关联'}"
                     if sdl else "系统图↔大样图：未建立直接关联"),
                ]
                confs = [sp["confidence"], dp["confidence"]] + ([sdl["confidence"]] if sdl else [])
                install_chains.append({
                    "chain_id": f"IC{len(install_chains) + 1:02d}",
                    "discipline": disc,
                    "subsystem": "/".join(subs) or "通用",
                    "building": str(sys_s.get("building") or ""),
                    "system_sheet": sid_sys, "system_title": sys_s.get("title") or "",
                    "detail_sheet": did, "detail_title": det_s.get("title") or "",
                    "plan_sheet": int(pid), "plan_title": plan_s.get("title") or "",
                    "status": "complete" if all_linked else "partial",
                    "confidence": round(min(confs), 2),
                    "links": {
                        "system_plan": sp["link_id"],
                        "install_detail_plan": dp["link_id"],
                        "system_detail": sdl["link_id"] if sdl else None,
                    },
                    "basis": basis,
                })

    install_summary = {
        "system_sheets": sum(1 for s in by_id.values()
                             if is_system_sheet(s) and s.get("discipline") in INSTALL_DISCIPLINES),
        "detail_sheets": len(install_details),
        "plan_sheets": len(mep_plan_sheets),
        "links": {
            "system_plan": sum(1 for l in links if l["type"] == "system_plan"),
            "install_detail_plan": sum(1 for l in links if l["type"] == "install_detail_plan"),
            "system_detail": sum(1 for l in links if l["type"] == "system_detail"),
        },
        "chains": len(install_chains),
        "complete": sum(1 for c in install_chains if c["status"] == "complete"),
        "partial": sum(1 for c in install_chains if c["status"] == "partial"),
    }

    summary = {
        "links": dict(_count(l["type"] for l in links)),
        "link_total": len(links),
        "weak_links": sum(1 for l in links if l["status"] == "weak"),
        "missing": len(missing),
        "missing_warn": sum(1 for m in missing if m.get("severity") == "warn"),
        "consistency": {
            "pass": sum(1 for c in checks if c["status"] == "pass"),
            "mismatch": sum(1 for c in checks if c["status"] == "mismatch"),
            "unverified": sum(1 for c in checks if c["status"] == "unverified"),
            "total": len(checks),
        },
        "install": install_summary,
    }
    return {
        "meta": {
            "tool": "cad-drawing-segmenter/relations",
            "version": VERSION,
            "generated_at": _now(),
            "sheet_count": len(sheets),
        },
        "links": links,
        "missing": missing,
        "consistency": checks,
        "install": {"summary": install_summary, "chains": install_chains},
        "summary": summary,
    }


def _count(items: Iterable[str]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for k in items:
        out[k] = out.get(k, 0) + 1
    return out


# ---------------------------------------------------------------------------
# 六、Markdown 渲染（追加到 report.md）
# ---------------------------------------------------------------------------

REL_TYPE_CN = {
    "system_plan": "系统图 ↔ 平面图",
    "install_detail_plan": "安装大样图 ↔ 平面图",
    "system_detail": "系统图 ↔ 安装大样图",
    "section_cut": "剖切索引 → 剖面图",
    "drawing_ref": "图号引用",
    "detail_index": "大样/详图索引",
    "detail_keyword": "大样关键词 ↔ 平面图",
}
STATUS_CN = {"linked": "已关联", "weak": "弱关联(待核对)"}
CHAIN_STATUS_CN = {"complete": "✅ 三方对应完整", "partial": "⚠ 部分对应(待核对)"}
CHECK_CN = {"pass": "✅ 一致", "mismatch": "❌ 不一致", "unverified": "⚠ 待确认"}


def render_markdown(rel: Dict[str, Any], by_sheet: Optional[Dict[int, Dict[str, Any]]] = None) -> List[str]:
    links = rel.get("links") or []
    missing = rel.get("missing") or []
    checks = rel.get("consistency") or []
    if not links and not missing and not checks:
        return []

    def name(sid: int, fallback: str = "") -> str:
        if by_sheet and sid in by_sheet:
            return _label(by_sheet[sid])
        return fallback or f"#{sid:02d}"

    lines: List[str] = []
    lines.append("## 五、跨图关联关系（系统图 / 大样图 / 平面图 / 剖面图）")
    lines.append("")
    if links:
        lines.append(f"共 {len(links)} 条关联（弱关联 {sum(1 for l in links if l['status'] == 'weak')} 条，需人工确认）：")
        lines.append("")
        lines.append("| 编号 | 关系类型 | 图纸 A | 图纸 B | 状态 | 置信度 | 依据 |")
        lines.append("|---|---|---|---|---|---:|---|")
        for l in links:
            ev = "；".join(l.get("evidence") or [])
            lines.append(
                f"| {l['link_id']} | {REL_TYPE_CN.get(l['type'], l['type'])} | "
                f"{name(l['from_sheet'], l.get('from_title', ''))} | {name(l['to_sheet'], l.get('to_title', ''))} | "
                f"{STATUS_CN.get(l['status'], l['status'])} | {l['confidence']} | {ev} |"
            )
        lines.append("")
    chains = (rel.get("install") or {}).get("chains") or []
    if chains:
        isum = (rel.get("summary") or {}).get("install") or {}
        lines.append("### 安装专业三图对应（系统图 ↔ 大样图 ↔ 平面图）")
        lines.append("")
        lines.append(
            f"共 {len(chains)} 条对应链：三方对应完整 {isum.get('complete', 0)} 条、"
            f"部分对应 {isum.get('partial', 0)} 条（需人工核对）。"
        )
        lines.append("")
        lines.append("| 编号 | 专业/子系统 | 系统图 | 大样图 | 平面图 | 系统↔平面 | 大样↔平面 | 系统↔大样 | 状态 |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for ch in chains:
            lk = ch.get("links") or {}
            lines.append(
                f"| {ch['chain_id']} | {ch['discipline']}/{ch['subsystem']} | "
                f"{name(ch['system_sheet'], ch.get('system_title', ''))} | "
                f"{name(ch['detail_sheet'], ch.get('detail_title', ''))} | "
                f"{name(ch['plan_sheet'], ch.get('plan_title', ''))} | "
                f"{lk.get('system_plan') or '—'} | {lk.get('install_detail_plan') or '—'} | "
                f"{lk.get('system_detail') or '—'} | {CHAIN_STATUS_CN.get(ch['status'], ch['status'])} |"
            )
        lines.append("")
        lines.append("**对应依据：**")
        lines.append("")
        for ch in chains:
            lines.append(f"- **{ch['chain_id']}**：{'；'.join(ch.get('basis') or [])}")
        lines.append("")
    if missing:
        lines.append("**缺口与提示：**")
        lines.append("")
        for m in missing:
            icon = "⚠️" if m.get("severity") == "warn" else "ℹ️"
            lines.append(f"- {icon} {m.get('evidence')}")
        lines.append("")
    if not links and not missing:
        lines.append("未发现系统图↔平面图、大样图↔平面图或剖切索引↔剖面图的可识别关联。")
        lines.append("")

    if checks:
        lines.append("## 六、剖面图 ↔ 配筋图 一致性核对")
        lines.append("")
        c = rel.get("summary", {}).get("consistency", {})
        lines.append(f"共 {len(checks)} 项核对：一致 {c.get('pass', 0)}、不一致 {c.get('mismatch', 0)}、待确认 {c.get('unverified', 0)}。")
        lines.append("")
        lines.append("| 编号 | 剖面图 | 配筋图 | 梁编号 | 对应依据 | 结论 | 说明 |")
        lines.append("|---|---|---|---|---|---|---|")
        for ck in checks:
            bad = [f"{it['item']}（剖面 {it['section']} ≠ 配筋图 {it['plan']}）"
                   for it in ck.get("items", []) if it.get("ok") is False]
            good = sum(1 for it in ck.get("items", []) if it.get("ok") is True)
            if ck["status"] == "mismatch":
                desc = "；".join(bad) or "见明细"
            elif ck["status"] == "pass":
                desc = f"{good} 项一致"
            else:
                desc = "标注项不足，需人工核对"
            lines.append(
                f"| {ck['check_id']} | {name(ck['section_sheet'], ck.get('section_title', ''))} | "
                f"{name(ck['plan_sheet'], ck.get('plan_title', ''))} | {ck['beam']} | {ck['basis']} | "
                f"{CHECK_CN.get(ck['status'], ck['status'])} | {desc} |"
            )
        lines.append("")
        lines.append("**逐项明细：**")
        lines.append("")
        for ck in checks:
            detail = "；".join(_item_text(it) for it in ck.get("items", [])) or "无"
            lines.append(f"- **{ck['check_id']}** · {ck['beam']}：{detail}")
        lines.append("")
        lines.append("> 核对口径：截面 b×h、箍筋直径@加密区/非加密区(肢数)、上部纵筋、下部纵筋、侧面筋 G/N；"
                     "集中标注“上；下”分号前为上部通长筋、分号后为下部通长筋；剖面图未写“上部/下部”时按图面上下位置推断。"
                     "标为“待确认”的项属于一方未标注或标注不全，不代表错误。")
        lines.append("")
    return lines