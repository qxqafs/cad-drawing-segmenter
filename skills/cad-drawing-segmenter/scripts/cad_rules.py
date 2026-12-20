# -*- coding: utf-8 -*-
"""
cad_rules.py — 建筑 CAD 图纸分类规则引擎（零第三方依赖）

职责：
  1. 文本清洗（MTEXT 控制码、全半角、CAD 特殊符号 %%c/%%d/%%p）
  2. 从图名 / 图签 / 图层 / 块名 / 布局名 / 文件名中判定：
       专业（建筑/结构/给排水/电气/暖通/总图/装配式…）
       图种（平面图 / 梁配筋图 / 板配筋图 / 柱平法施工图 / 总说明 …）
       构件（柱 / 墙柱 / 梁 / 板 / 梁板 / 楼梯 / 基础 / 桩 / 承台 / 节点 …）
       楼层（一层 / 2~11层 / 标准层 / 屋面层 / 地下1层 / 基础层 / 通用 …）
       图号、比例、楼号
  3. 输出可追溯的 evidence + reasoning（“AI 的判定思考链”）+ confidence + conflicts

设计原则（与 SKILL.md / references 中公开的规则一致）：
  - 证据优先级：图签明确字段 > 图名文字 > 图号前缀 > 专业字段 > 图层/块名 > 正文文字 > 文件名/布局名
  - 图名中的“配筋/平法/施工图”是结构专业的强信号；“平面图”本身不等于建筑专业
  - 楼层只认图名/图签里的楼层词，不把“3#楼”“3.600”等误当楼层
  - 任何冲突都写入 conflicts 并降低置信度，交给人工复核
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

VERSION = "1.3.0"

# ---------------------------------------------------------------------------
# 一、文本清洗
# ---------------------------------------------------------------------------

_TRAD_MAP = str.maketrans({
    "層": "层", "鋼": "钢", "筋": "筋", "圖": "图", "紙": "纸", "設": "设", "計": "计",
    "結": "结", "構": "构", "牆": "墙", "樑": "梁", "闆": "板", "柱": "柱",
    "樓": "楼", "梯": "梯", "詳": "详", "圖": "图", "說": "说", "明": "明",
    "電": "电", "氣": "气", "給": "给", "排": "排", "水": "水", "暖": "暖", "通": "通",
    "總": "总", "層": "层", "標": "标", "準": "准", "屋": "屋", "面": "面",
    "門": "门", "窗": "窗", "大": "大", "樣": "样", "節": "节", "點": "点",
    "基": "基", "礎": "础", "樁": "桩", "承": "承", "台": "台",
    "號": "号", "專": "专", "業": "业", "比": "比", "例": "例",
})


def clean_text(value: Any) -> str:
    """把 CAD 文字清洗成便于匹配的单行字符串。"""
    if value is None:
        return ""
    s = str(value)
    # MTEXT / 特殊控制码
    s = s.replace("%%c", "Φ").replace("%%C", "Φ")
    s = s.replace("%%d", "°").replace("%%D", "°")
    s = s.replace("%%p", "±").replace("%%P", "±")
    s = s.replace("\\P", " ").replace("\\p", " ")
    s = re.sub(r"\\[A-Za-z][^;\\]*;", "", s)      # \A1; \H0.8x; 等格式码
    s = re.sub(r"\\[A-Za-z]", "", s)               # \L \l 等
    s = s.replace("{", "").replace("}", "")
    s = unicodedata.normalize("NFKC", s)
    s = s.translate(_TRAD_MAP)
    # 常见钢筋符号统一
    s = re.sub(r"[φΦ∮ØøФф]", "Φ", s)
    s = s.replace("；", ";").replace("：", ":").replace("（", "(").replace("）", ")")
    s = s.replace("＃", "#").replace("－", "-").replace("—", "-").replace("–", "-")
    s = s.replace("～", "~").replace("至", "~")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def compact(s: str) -> str:
    """去掉所有空白，用于中文关键词匹配。"""
    return re.sub(r"\s+", "", clean_text(s))


# ---------------------------------------------------------------------------
# 二、常量字典
# ---------------------------------------------------------------------------

DISCIPLINES: Dict[str, List[str]] = {
    "结构": [
        "结构", "结施", "结构设计", "结构施工图", "平法", "配筋", "钢筋", "梁平法", "板平法",
        "柱平法", "墙柱", "边缘构件", "剪力墙", "框架梁", "框架柱", "构造柱", "圈梁", "过梁",
        "基础平面", "基础详图", "桩位", "桩基", "承台", "筏板", "独立基础", "条形基础",
        "后浇带", "预留洞", "预埋件", "锚杆", "人防结构", "KL", "WKL", "KZ", "YBZ", "GBZ",
        "Φ", "混凝土强度", "保护层", "抗震等级",
    ],
    "建筑": [
        "建筑", "建施", "建筑设计", "建筑设计说明", "建筑平面", "立面图", "剖面图", "门窗表",
        "门窗大样", "墙身大样", "卫生间大样", "楼梯详图", "防火分区", "装修表", "做法表",
        "指北针", "散水", "坡道", "台阶", "屋面排水", "房间名称", "建筑面积", "建筑构造",
        "总平面图", "竖向设计",
    ],
    "给排水": [
        "给排水", "给水", "排水", "消防", "喷淋", "消火栓", "水施", "雨水", "中水", "热水",
        "水泵房", "水箱间", "卫生器具", "给水系统", "排水系统", "管道井", "水表", "阀门井",
    ],
    "电气": [
        "电气", "强电", "弱电", "照明", "动力", "消防报警", "火灾报警", "防雷接地", "电施",
        "配电箱", "配电系统", "桥架", "应急照明", "智能化", "电视", "电话", "网络", "接地",
        "充电桩", "变配电", "发电机", "消防控制室", "消防控制", "火灾自动报警", "消防联动",
    ],
    "暖通": [
        "暖通", "通风", "空调", "防排烟", "排烟", "新风", "风管", "冷热源", "暖施",
        "风机", "风口", "冷凝水", "采暖", "地暖", "机房详图",
    ],
    "总图": ["总图", "总平面", "竖向设计", "管线综合", "道路", "绿化", "市政", "海绵城市", "管综"],
    "装配式": ["装配式", "叠合板", "预制柱", "预制梁", "预制墙", "PC构件", "灌浆", "深化设计", "桁架筋"],
}

# 图号前缀 → 专业
DRAWING_NO_PREFIX = [
    (r"^(?:结施|结|GS|JG|S)[-_]?\d", "结构"),
    (r"^(?:建施|建|JS|A|JZ)[-_]?\d", "建筑"),
    (r"^(?:水施|给排水|SS|P|PL|WS)[-_]?\d", "给排水"),
    (r"^(?:电施|电|DS|E|EL|DQ)[-_]?\d", "电气"),
    (r"^(?:暖施|暖通|通施|NT|HVAC|T)[-_]?\d", "暖通"),
    (r"^(?:总施|总图|ZT|Z)[-_]?\d", "总图"),
    (r"^(?:装施|装配|PC|ZP)[-_]?\d", "装配式"),
]

# 图种规则：code, 名称模板, 构件, 正则, 允许专业(None=不限), 优先级(越大越具体), 是否通用图
RULES: List[Dict[str, Any]] = [
    # ---------------- 结构 ----------------
    dict(code="struct_general_notes", name="结构设计总说明", element="总说明",
         pattern=r"结构(?:设计)?(?:总)?说明|结构设计总说明|结构总说明|结构设计说明",
         disciplines={"结构"}, priority=90, universal=True),
    dict(code="struct_section", name="结构剖面图（配筋剖面）", element="剖面",
         pattern=r"(?:结构|配筋|钢筋|梁|柱|墙)?剖面(?:配筋)?图|剖面配筋图|截面配筋图",
         disciplines={"结构"}, priority=78),
    dict(code="struct_wall_column_plan", name="墙柱平法施工图（墙柱配筋图）", element="墙柱",
         pattern=r"墙柱(?:平法)?(?:施工图|配筋图|定位图|布置图)|墙柱平法|剪力墙(?:平法)?(?:施工图|配筋图|布置图)|剪力墙配筋|边缘构件(?:配筋|大样|详图)|暗柱(?:配筋|大样|详图)|约束边缘构件|构造边缘构件",
         disciplines={"结构"}, priority=100),
    dict(code="struct_column_detail", name="柱大样详图", element="柱",
         pattern=r"柱(?:大样|详图|截面详图|配筋大样|截面配筋)",
         disciplines={"结构"}, priority=95),
    dict(code="struct_column_plan", name="柱平法施工图（柱配筋图）", element="柱",
         pattern=r"柱(?:平法)?(?:施工图|配筋图|平面布置图|布置图)|柱平法|框架柱配筋|柱配筋",
         disciplines={"结构"}, priority=90),
    dict(code="struct_beam_slab_plan", name="梁板配筋图（梁板平法施工图）", element="梁板",
         pattern=r"梁板(?:平法)?(?:施工图|配筋图|配筋|布置图)|梁板配筋",
         disciplines={"结构"}, priority=93),
    dict(code="struct_beam_plan", name="梁配筋图（梁平法施工图）", element="梁",
         pattern=r"梁(?:平法)?(?:施工图|配筋图|配筋|布置图)|梁平法|框架梁配筋|次梁配筋|屋面梁配筋|连梁配筋|KL\d*\s*[\(（]?\d*",
         disciplines={"结构"}, priority=88),
    dict(code="struct_slab_plan", name="板配筋图（板平法施工图）", element="板",
         pattern=r"板(?:平法)?(?:施工图|配筋图|配筋|布置图)|板平法|楼板配筋|屋面板配筋|板钢筋|板负筋|板受力筋",
         disciplines={"结构"}, priority=87),
    dict(code="struct_stair_detail", name="楼梯结构详图（楼梯配筋图）", element="楼梯",
         pattern=r"楼梯(?:结构)?(?:详图|配筋图|施工图|大样图?|平面图|剖面图)",
         disciplines={"结构"}, priority=80),
    dict(code="struct_pile_plan", name="桩位平面图", element="桩",
         pattern=r"桩位(?:平面)?(?:布置)?图|桩基(?:平面)?(?:布置)?图|试桩(?:平面)?图|桩平面图",
         disciplines={"结构"}, priority=92),
    dict(code="struct_pile_cap", name="承台平面布置图/详图", element="承台",
         pattern=r"承台(?:平面|布置|配筋|详)?图|承台大样|承台详图",
         disciplines={"结构"}, priority=86),
    dict(code="struct_foundation_detail", name="基础详图", element="基础",
         pattern=r"基础(?:详图|大样)|独立基础(?:详图|大样)|筏板(?:详图|大样)|条形基础(?:详图|大样)|承台(?:详图|大样)",
         disciplines={"结构"}, priority=89),
    dict(code="struct_foundation_plan", name="基础平面布置图", element="基础",
         pattern=r"基础(?:平面)?(?:布置)?图|基础平面图|筏板(?:平面)?(?:布置)?图|底板(?:平面)?(?:布置)?图",
         disciplines={"结构"}, priority=85),
    dict(code="struct_node_detail", name="节点详图/构造大样", element="节点",
         pattern=r"(?:节点|构造|预埋|预留洞|预留孔洞|后浇带|变形缝)(?:详图|大样|图)",
         disciplines={"结构"}, priority=70),
    dict(code="struct_plan_layout", name="结构平面布置图", element="结构平面",
         pattern=r"结构(?:平面)?(?:布置)?图|楼层结构平面图|屋面结构平面图|结构平面图|结构布置图",
         disciplines={"结构"}, priority=60),

    # ---------------- 建筑 ----------------
    dict(code="arch_general_notes", name="建筑设计总说明", element="总说明",
         pattern=r"建筑(?:设计)?(?:总)?说明|建筑总说明|建筑设计说明|建筑设计总说明|设计总说明",
         disciplines={"建筑"}, priority=90, universal=True),
    dict(code="arch_site_plan", name="总平面图", element="总平面",
         pattern=r"总平面图|总平面布置图|竖向设计图|管线综合图|总图",
         disciplines={"建筑", "总图"}, priority=90),
    dict(code="arch_window_door", name="门窗表/门窗大样", element="门窗",
         pattern=r"门窗表|门窗大样|门窗详图|门窗立面图|门窗汇总表",
         disciplines={"建筑"}, priority=90, universal=True),
    dict(code="arch_fire_zone", name="防火分区平面图", element="防火分区",
         pattern=r"防火分区(?:平面)?图",
         disciplines={"建筑"}, priority=92),
    dict(code="arch_elevation", name="立面图", element="立面",
         pattern=r"立面图|立面展开图|立面索引图|外立面图",
         disciplines={"建筑"}, priority=75),
    dict(code="arch_section", name="剖面图", element="剖面",
         pattern=r"剖面图|剖面详图",
         disciplines={"建筑"}, priority=75),
    dict(code="arch_stair_detail", name="楼梯详图", element="楼梯",
         pattern=r"楼梯(?:详图|大样图?|平面图|剖面图|节点图)",
         disciplines={"建筑"}, priority=80),
    dict(code="arch_roof_plan", name="屋顶平面图", element="屋面",
         pattern=r"(?:屋顶|屋面)(?:排水)?(?:平面图|布置图)|屋面排水平面图",
         disciplines={"建筑"}, priority=85),
    dict(code="arch_floor_plan", name="建筑平面图", element="平面",
         pattern=r"(?:建筑)?(?:平面图|平面布置图|铺装平面图|天花布置图|吊顶布置图)",
         disciplines={"建筑"}, priority=50),

    # ---------------- 给排水 ----------------
    dict(code="plumb_general_notes", name="给排水设计说明", element="总说明",
         pattern=r"给排水(?:设计)?(?:总)?说明",
         disciplines={"给排水"}, priority=90, universal=True),
    dict(code="plumb_dynamic", name="{g1}{g2}", element="{g1}",
         pattern=r"((?:给水|排水|消防|喷淋|消火栓|雨水|中水|热水|污废水|废水|给排水)[^\s]{0,8}?)(平面图|系统图|原理图|详图|大样图?|布置图)",
         disciplines={"给排水"}, priority=70),

    # ---------------- 电气 ----------------
    dict(code="elec_general_notes", name="电气设计说明", element="总说明",
         pattern=r"电气(?:设计)?(?:总)?说明|强电设计说明|弱电设计说明",
         disciplines={"电气"}, priority=90, universal=True),
    dict(code="elec_dynamic", name="{g1}{g2}", element="{g1}",
         pattern=r"((?:电气|强电|弱电|照明|动力|消防报警|火灾报警|防雷接地|应急照明|智能化|电视|电话|网络|配电|充电桩|变配电)[^\s]{0,8}?)(平面图|系统图|原理图|详图|大样图?|布置图)",
         disciplines={"电气"}, priority=70),

    # ---------------- 暖通 ----------------
    dict(code="hvac_general_notes", name="暖通设计说明", element="总说明",
         pattern=r"暖通(?:设计)?(?:总)?说明|通风(?:空调)?设计说明",
         disciplines={"暖通"}, priority=90, universal=True),
    dict(code="hvac_dynamic", name="{g1}{g2}", element="{g1}",
         pattern=r"((?:暖通|通风|空调|防排烟|排烟|新风|风管|水管|冷热源|采暖|地暖|风机)[^\s]{0,8}?)(平面图|系统图|原理图|详图|大样图?|布置图)",
         disciplines={"暖通"}, priority=70),

    # ---------------- 装配式 ----------------
    dict(code="pc_dynamic", name="{g1}{g2}", element="预制构件",
         pattern=r"((?:装配式|叠合板|预制柱|预制梁|预制墙|PC构件|预制构件)[^\s]{0,8}?)(平面图|拆分图|深化图|布置图|详图|大样图?|配筋图)",
         disciplines={"装配式"}, priority=85),
]

_COMPILED_RULES = [(r, re.compile(r["pattern"], re.IGNORECASE)) for r in RULES]

# 标题栏常见字段
FIELD_PATTERNS = {
    "图名": r"(?:图\s*名|图纸名称|图名及图号|名称)\s*[:：]?\s*([^\s:：]{1,40})",
    "图号": r"(?:图\s*号|图纸编号|图号/图名)\s*[:：]?\s*([A-Za-z0-9\u4e00-\u9fa5\-_/#.]{1,30})",
    "专业": r"(?:专\s*业|专业名称)\s*[:：]?\s*([\u4e00-\u9fa5]{2,6})",
    "比例": r"(?:比\s*例)\s*[:：]?\s*(1\s*[:：]\s*\d{1,4})",
    "层数": r"(?:层\s*数|楼\s*层|所在楼层)\s*[:：]?\s*([^\s:：]{1,20})",
    "工程名称": r"(?:工程名称|项目名称)\s*[:：]?\s*([^\s:：]{1,40})",
    "子项名称": r"(?:子项名称|单体名称|子项)\s*[:：]?\s*([^\s:：]{1,40})",
    "设计阶段": r"(?:设计阶段)\s*[:：]?\s*([^\s:：]{1,20})",
    "日期": r"(?:日\s*期)\s*[:：]?\s*(\d{4}[./年-]\d{1,2}[./月-]?\d{0,2})",
}
_FIELD_COMPILED = {k: re.compile(v) for k, v in FIELD_PATTERNS.items()}

# ATTRIB 标签别名
ATTRIB_TAG_MAP = {
    "图名": {"图名", "图纸名称", "TITLE", "DWGNAME", "DRAWING_NAME", "SHEET_TITLE", "TITLE1"},
    "图号": {"图号", "图纸编号", "DWGNO", "DRAWING_NO", "SHEET_NO", "SHEETNO", "NO"},
    "专业": {"专业", "DISCIPLINE", "SPECIALTY", "MAJOR"},
    "比例": {"比例", "SCALE"},
    "层数": {"层数", "楼层", "FLOOR", "STOREY"},
    "工程名称": {"工程名称", "项目名称", "PROJECT", "PROJECT_NAME"},
}

# 楼层
_CN_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def cn_to_int(token: str) -> Optional[int]:
    """把中文楼层数字（一、十一、二十、二十一）转为整数。"""
    token = token.strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in _CN_NUM:
        return _CN_NUM[token]
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    total = 0
    for ch in token:
        if ch not in _CN_NUM:
            return None
        total = total * 10 + _CN_NUM[ch]
    return total


def int_to_cn(n: int) -> str:
    digits = "零一二三四五六七八九"
    if n <= 0:
        return str(n)
    if n < 10:
        return digits[n]
    if n < 20:
        return "十" + (digits[n % 10] if n % 10 else "")
    if n < 100:
        return digits[n // 10] + "十" + (digits[n % 10] if n % 10 else "")
    return str(n)


@dataclass
class FloorMention:
    raw: str
    key: str            # 归一化排序键：基础层=-99, 地下n层=-n, n层=n, 屋面=100 ...
    display: str        # 展示名：一层 / 2~11层 / 屋面层
    kind: str           # explicit / range / standard / roof / basement / special / foundation
    start: int = 0
    end: int = 0


_FLOOR_CN = "一二三四五六七八九十两"
_CN_NUM_PAT = f"[{_FLOOR_CN}]+"


def _parse_floor_token(token: str) -> Optional[int]:
    return cn_to_int(token)


def parse_floor_mentions(text: str) -> List[FloorMention]:
    """从一段文字中抽取所有楼层提及（已做区间屏蔽，避免“地下一层”重复命中“一层”）。"""
    raw = clean_text(text)
    s = compact(raw)
    if not s:
        return []
    masked = list(s)
    out: List[FloorMention] = []

    def add(m: re.Match, key: str, display: str, kind: str):
        out.append(FloorMention(m.group(0), key, display, kind, m.start(), m.end()))
        for i in range(m.start(), m.end()):
            masked[i] = "\u0000"

    def finditer_todo(pat: str):
        return list(re.finditer(pat, "".join(masked)))

    # 1. 地下 n 层 / 负 n 层
    for m in finditer_todo(rf"(?:地下(?:室)?|负)(?:第)?({_CN_NUM_PAT}|\d+)层"):
        n = _parse_floor_token(m.group(1))
        if n:
            add(m, f"-{n}", f"地下{n}层", "basement")
    # 2. 地下室（未注明层数）
    for m in finditer_todo(r"地下室(?:底板|顶板|结构)?(?!\d)"):
        add(m, "-0.5", "地下室", "basement")
    # 3. B1 / B2（前后不能是字母数字）
    for m in finditer_todo(r"(?<![A-Za-z0-9])B(\d{1,2})(?:[Ff])?(?![A-Za-z0-9])"):
        n = int(m.group(1))
        if 1 <= n <= 6:
            add(m, f"-{n}", f"地下{n}层", "basement")
    # 4. 楼层区间：2~11层 / 二~十一层
    for m in finditer_todo(rf"(\d+|{_CN_NUM_PAT})~(\d+|{_CN_NUM_PAT})层"):
        a, b = _parse_floor_token(m.group(1)), _parse_floor_token(m.group(2))
        if a and b and 0 < a <= b <= 200:
            add(m, str(a), f"{a}~{b}层", "range")
    # 5. 阿拉伯数字楼层：3层 / 3F / 第3层（前后都不能紧贴字母/数字，避免把 FL-1、WL-2FL-1 误读成 2F）
    for m in finditer_todo(r"(?<![A-Za-z0-9])(?:第)?(\d{1,3})(?:F|f|层)(?![A-Za-z0-9#＃号])"):
        n = int(m.group(1))
        if 1 <= n <= 200:
            add(m, str(n), f"{n}层", "explicit")
    # 6. 中文数字楼层：一层 / 第两层
    for m in finditer_todo(rf"(?:第)?({_CN_NUM_PAT})层"):
        n = _parse_floor_token(m.group(1))
        if n and 1 <= n <= 200:
            add(m, str(n), f"{n}层", "explicit")
    # 7. 特殊楼层
    specials = [
        (r"首层|底层|地面层|一层地面", "1", "1层", "explicit"),
        (r"标准层", "标准层", "标准层", "standard"),
        (r"(?:屋面|屋顶)(?:层|板|梁|结构)?", "屋面层", "屋面层", "roof"),
        (r"机房层|电梯机房|水箱间|屋顶机房", "机房层", "机房层", "special"),
        (r"转换层", "转换层", "转换层", "special"),
        (r"避难层", "避难层", "避难层", "special"),
        (r"架空层", "架空层", "架空层", "special"),
        (r"夹层", "夹层", "夹层", "special"),
        (r"地梁层", "地梁层", "地梁层", "special"),
        (r"(?:基础层|基础顶|基础底板|基础)", "基础层", "基础层", "foundation"),
    ]
    for pat, key, disp, kind in specials:
        for m in finditer_todo(pat):
            if "".join(masked[m.start():m.end()]).strip("\u0000"):
                add(m, key, disp, kind)
    # 按出现位置排序
    out.sort(key=lambda x: x.start)
    return out


def floor_sort_value(key: str) -> float:
    """用于排序的楼层数值：基础层=-99，地下n层=-n，n层=n，屋面=100，机房=101。"""
    try:
        return float(key)
    except (TypeError, ValueError):
        pass
    mapping = {
        "基础层": -99, "地梁层": -50, "地下室": -0.5, "标准层": 50,
        "转换层": 51, "避难层": 52, "架空层": 53, "夹层": 54,
        "屋面层": 100, "机房层": 101, "通用": 200, "未识别": 999,
    }
    return mapping.get(key, 999)


# ---------------------------------------------------------------------------
# 三、字段抽取 & 证据收集
# ---------------------------------------------------------------------------

@dataclass
class TextItem:
    text: str
    height: float = 0.0
    x: float = 0.0
    y: float = 0.0
    layer: str = ""
    kind: str = "TEXT"          # TEXT / MTEXT / ATTRIB / DIMENSION / TABLE
    tag: str = ""               # ATTRIB tag
    source: str = "text"        # text / title_field

    def to_dict(self) -> Dict[str, Any]:
        return {"text": self.text, "height": round(self.height, 1),
                "x": round(self.x, 1), "y": round(self.y, 1),
                "layer": self.layer, "kind": self.kind, "tag": self.tag}


def extract_title_block_fields(texts: Iterable[str], attribs: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """从文本中抽取图签字段（图名/图号/专业/比例/层数...）。"""
    fields: Dict[str, str] = {}
    if attribs:
        for tag, val in attribs.items():
            tag_clean = compact(tag).upper()
            val_clean = clean_text(val)
            if not val_clean:
                continue
            for field_name, aliases in ATTRIB_TAG_MAP.items():
                if tag_clean in {compact(a).upper() for a in aliases} or any(
                        compact(a).upper() in tag_clean for a in aliases if len(a) >= 2 and a.isascii()):
                    fields.setdefault(field_name, val_clean)
    for t in texts:
        s = clean_text(t)
        if not s:
            continue
        for field_name, pat in _FIELD_COMPILED.items():
            if field_name in fields:
                continue
            m = pat.search(s)
            if m:
                val = clean_text(m.group(1)).strip(" :：")
                if val and len(val) <= 60:
                    fields[field_name] = val
    return fields


_TITLE_SUFFIX_RE = re.compile(
    r"(?:平面图|布置图|施工图|配筋图|详图|大样图?|立面图|剖面图|总说明|设计说明|说明|门窗表|"
    r"系统图|原理图|轴测图|节点图|定位图|拆分图|深化图|展开图|布置图|表|图)$"
)
_TITLE_BAD_RE = re.compile(r"^(?:图名|图号|专业|比例|层数|日期|设计|校对|审核|审定|制图|工程名称|子项名称)")


def pick_title(candidates: List[TextItem], fields: Dict[str, str]) -> Tuple[str, List[str]]:
    """从候选文字中挑出最可信的图名，并返回理由。"""
    reasons: List[str] = []
    if fields.get("图名"):
        reasons.append(f"图签字段“图名”={fields['图名']!r}（最高优先级）")
        return fields["图名"], reasons

    scored: List[Tuple[float, TextItem]] = []
    for item in candidates:
        t = clean_text(item.text)
        if not t or len(t) < 3 or len(t) > 40:
            continue
        if _TITLE_BAD_RE.match(t):
            continue
        if not _TITLE_SUFFIX_RE.search(compact(t)):
            continue
        score = 1.0
        score += min(item.height / 500.0, 3.0) if item.height > 0 else 0
        if item.kind == "MTEXT":
            score += 0.3
        scored.append((score, item))
    if not scored:
        return "", reasons
    scored.sort(key=lambda x: x[0], reverse=True)
    best = scored[0][1]
    reasons.append(
        f"候选图名 {clean_text(best.text)!r}（字高 {best.height:.0f}，匹配图名后缀，候选 {len(scored)} 个，得分最高）"
    )
    return clean_text(best.text), reasons


# ---------------------------------------------------------------------------
# 四、核心分类
# ---------------------------------------------------------------------------

def _score_discipline(discipline: str, title: str, all_text: str, layers: List[str],
                      blocks: List[str], fields: Dict[str, str], file_name: str,
                      layout_name: str) -> Dict[str, Any]:
    kws = DISCIPLINES[discipline]
    score = 0.0
    hits: List[str] = []

    # 1) 图签“专业”字段
    field_val = fields.get("专业", "")
    if field_val and (discipline in field_val or field_val == discipline):
        score += 5
        hits.append(f"图签专业字段={field_val!r}(+5)")

    # 2) 图号前缀
    dwg_no = fields.get("图号", "")
    for pat, disc in DRAWING_NO_PREFIX:
        if disc == discipline and dwg_no and re.search(pat, compact(dwg_no).upper()):
            score += 4
            hits.append(f"图号前缀 {dwg_no!r} 命中 {disc}(+4)")

    # 3) 图名关键词
    t_compact = compact(title)
    title_hits = [k for k in kws if compact(k) and compact(k) in t_compact]
    if title_hits:
        score += 3 * min(len(title_hits), 3)
        hits.append(f"图名关键词 {title_hits[:5]}(+{3 * min(len(title_hits), 3)})")

    # 4) 正文关键词
    all_compact = compact(all_text)
    text_hits = [k for k in kws if compact(k) and compact(k) in all_compact]
    if text_hits:
        score += min(len(text_hits), 4) * 0.6
        hits.append(f"正文关键词 {text_hits[:6]}(+{min(len(text_hits), 4) * 0.6:.1f})")

    # 5) 图层 / 块名
    layer_blob = compact(" ".join(layers + blocks)).upper()
    layer_hits = [k for k in kws if compact(k) and compact(k).upper() in layer_blob]
    if layer_hits:
        score += min(len(layer_hits), 3) * 0.8
        hits.append(f"图层/块名关键词 {layer_hits[:5]}(+{min(len(layer_hits), 3) * 0.8:.1f})")

    # 6) 布局名 / 文件名
    name_blob = compact(file_name + " " + layout_name).upper()
    name_hits = [k for k in kws if compact(k) and compact(k).upper() in name_blob]
    if name_hits:
        score += min(len(name_hits), 2) * 0.5
        hits.append(f"文件名/布局名关键词 {name_hits[:3]}(+{min(len(name_hits), 2) * 0.5:.1f})")

    # 7) 钢筋标注特征（强结构信号）
    if discipline == "结构":
        rebar = len(re.findall(r"Φ\d+@\d+|KL\d+|KZ\d+|WKL\d+|YBZ\d*|LB\d+|Φ\d+\s*;|B\s*X\s*Y", clean_text(all_text)))
        if rebar:
            bonus = min(rebar, 5) * 0.5
            score += bonus
            hits.append(f"平法/配筋标注特征 {rebar} 处(+{bonus:.1f})")

    return {"score": round(score, 2), "hits": hits}


def _match_rules(text: str, discipline: Optional[str], source_weight: float,
                 source_name: str) -> List[Dict[str, Any]]:
    """返回一段文字命中的所有图种规则，带加权得分。"""
    s = compact(text)
    if not s:
        return []
    out = []
    for rule, rx in _COMPILED_RULES:
        if discipline and discipline not in rule["disciplines"]:
            continue
        m = rx.search(s)
        if not m:
            continue
        name = rule["name"]
        element = rule["element"]
        groups = [g or "" for g in m.groups()] if m.groups() else []
        for i, g in enumerate(groups, start=1):
            name = name.replace("{g%d}" % i, g)
            element = element.replace("{g%d}" % i, g)
        out.append({
            "code": rule["code"], "name": name, "element": element,
            "priority": rule["priority"], "universal": rule.get("universal", False),
            "matched": m.group(0), "source": source_name,
            "weighted": round(rule["priority"] * source_weight, 2),
        })
    return out


_DWG_NO_LOOSE_CN = re.compile(r"(?:建施|结施|水施|电施|暖施|通施|总施|装施|建筑|结构|给排水|电气|暖通)[-_]?\d{1,3}(?:[-_]\d{1,3})?")
_DWG_NO_LOOSE_EN = re.compile(r"(?<![A-Za-z])(?:JS|GS|JG|SS|DS|EL|NT|HVAC|ZT|PC)[-_]?\d{1,3}(?![0-9])")


def find_drawing_no_loose(text: str) -> str:
    s = compact(text)
    m = _DWG_NO_LOOSE_CN.search(s)
    if m:
        return m.group(0)
    m = _DWG_NO_LOOSE_EN.search(s.upper())
    return m.group(0) if m else ""


def _elevations(text: str) -> List[str]:
    s = clean_text(text)
    vals = re.findall(r"[±+\-]?\d{1,3}\.\d{3}", s)
    # 过滤比例 1:100 之类（不会匹配到）；去重保序
    seen, out = set(), []
    for v in vals:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _building(text: str) -> Optional[str]:
    s = compact(text)
    m = re.search(r"(\d{1,3})#楼", s) or re.search(r"(\d{1,3})号楼", s)
    if m:
        return f"{m.group(1)}#楼"
    m = re.search(r"([A-Z])座", s) or re.search(r"([A-Z])栋", s)
    if m:
        return f"{m.group(1)}座"
    return None


def _floor_table_standard(all_text: str) -> Optional[Dict[str, str]]:
    """从正文里找“标准层对应楼层”的楼层表线索。"""
    s = compact(all_text)
    pats = [
        r"(\d+|[一二三四五六七八九十]+)~(\d+|[一二三四五六七八九十]+)层[^\n]{0,20}?标准层",
        r"标准层[^\n]{0,20}?(\d+|[一二三四五六七八九十]+)~(\d+|[一二三四五六七八九十]+)层",
    ]
    for pat in pats:
        m = re.search(pat, s)
        if m:
            a, b = cn_to_int(m.group(1)), cn_to_int(m.group(2))
            if a and b:
                return {"range": f"{a}~{b}层", "raw": m.group(0)}
    return None


def classify_fields(
    texts: List[TextItem],
    layers: Optional[List[str]] = None,
    blocks: Optional[List[str]] = None,
    attribs: Optional[Dict[str, str]] = None,
    layout_name: str = "",
    file_name: str = "",
    source_label: str = "modelspace",
) -> Dict[str, Any]:
    """核心分类入口：输入一张图纸的文字/图层/块/布局名/文件名，返回分类 + 思考链。"""
    layers = layers or []
    blocks = blocks or []
    attribs = attribs or {}
    reasoning: List[str] = []
    conflicts: List[str] = []

    all_texts = [clean_text(t.text) for t in texts if clean_text(t.text)]
    all_text = " \n ".join(all_texts)
    fields = extract_title_block_fields(all_texts, attribs)
    if "图号" not in fields and all_text:
        loose_no = find_drawing_no_loose(all_text)
        if loose_no:
            fields["图号"] = loose_no
    if fields:
        summary = "，".join(f"{k}={v!r}" for k, v in list(fields.items())[:8])
        reasoning.append(f"① 图签字段抽取：{summary}")

    # ---- 图名 ----
    title_candidates = [t for t in texts if t.source != "title_field"]
    title, title_reasons = pick_title(title_candidates, fields)
    if not title:
        for cand in (layout_name, re.sub(r"\.(dxf|dwg|pdf)$", "", file_name, flags=re.I)):
            if cand and _TITLE_SUFFIX_RE.search(compact(cand)):
                title = clean_text(cand)
                title_reasons.append(f"退回使用名称 {title!r}")
                break
    if title:
        reasoning.append("② 图名判定：" + ("；".join(title_reasons) if title_reasons else f"采用 {title!r}"))
    else:
        reasoning.append("② 图名判定：未找到图签“图名”或标题文字，将依赖正文/图层/文件名")

    # ---- 专业 ----
    disc_scores = {
        d: _score_discipline(d, title, all_text, layers, blocks, fields, file_name, layout_name)
        for d in DISCIPLINES
    }
    ranked = sorted(disc_scores.items(), key=lambda kv: kv[1]["score"], reverse=True)
    top_disc, top_info = ranked[0]
    second_disc, second_info = ranked[1]
    if top_info["score"] < 1.0:
        discipline = None
        reasoning.append("③ 专业判定：证据不足，暂不指定专业")
    else:
        discipline = top_disc
        reasoning.append(
            f"③ 专业判定：{discipline}（得分 {top_info['score']}；" + "；".join(top_info["hits"][:6]) + "）"
        )
        if second_info["score"] > 0 and top_info["score"] - second_info["score"] < 1.5:
            conflicts.append(
                f"专业判定接近：{top_disc}={top_info['score']} vs {second_disc}={second_info['score']}"
            )

    # 图号 vs 图名 专业冲突检测
    dwg_no = fields.get("图号", "")
    if dwg_no and discipline:
        for pat, disc in DRAWING_NO_PREFIX:
            if re.search(pat, compact(dwg_no).upper()) and disc != discipline:
                conflicts.append(f"图号前缀指向“{disc}”，但综合判定为“{discipline}”")
            break

    # ---- 图种 / 构件 ----
    rule_hits: List[Dict[str, Any]] = []
    if title:
        rule_hits += _match_rules(title, discipline, 1.0, "图名")
    if fields.get("图名") and fields["图名"] != title:
        rule_hits += _match_rules(fields["图名"], discipline, 1.0, "图签图名")
    rule_hits += _match_rules(all_text, discipline, 0.45, "正文")
    if layout_name:
        rule_hits += _match_rules(layout_name, discipline, 0.70, "布局名")
    if file_name:
        rule_hits += _match_rules(file_name, discipline, 0.65, "文件名")

    chosen = None
    if rule_hits:
        rule_hits.sort(key=lambda h: (h["weighted"], h["priority"]), reverse=True)
        chosen = rule_hits[0]
        reasoning.append(
            f"④ 图种规则：图名/正文命中 {chosen['code']}（匹配 {chosen['matched']!r}，"
            f"来源={chosen['source']}，加权分 {chosen['weighted']}）→ {chosen['name']}，构件={chosen['element']}"
        )
        # 同分不同图种提示
        for other in rule_hits[1:3]:
            if other["code"] != chosen["code"] and other["weighted"] >= chosen["weighted"] - 0.5:
                conflicts.append(f"图种候选接近：{chosen['name']} vs {other['name']}")

    if not chosen:
        # 通用兜底
        t = compact(title) or compact(all_text[:200])
        code, name, element, universal = "generic", "未分类图纸", "未知", False
        if re.search(r"平面图|布置图", t):
            name = {"结构": "结构平面布置图", "建筑": "建筑平面图"}.get(discipline or "", f"{discipline or ''}平面图")
            code, element = "generic_plan", "平面"
        elif re.search(r"系统图|原理图", t):
            code, name, element = "generic_system", "系统图/原理图", "系统"
        elif re.search(r"详图|大样", t):
            code, name, element = "generic_detail", "节点详图/大样", "节点"
        elif re.search(r"总说明|设计说明|说明", t):
            code, name, element, universal = "generic_notes", "设计总说明", "总说明", True
        elif re.search(r"表$", t):
            code, name, element, universal = "generic_table", "表格", "表格", True
        chosen = {"code": code, "name": name, "element": element, "universal": universal,
                  "matched": "", "source": "fallback", "weighted": 0}
        reasoning.append(f"④ 图种规则：无规则直接命中，按兜底规则判定为 {name}")

    drawing_type = chosen["name"]
    element = chosen["element"]
    type_code = chosen["code"]
    universal = bool(chosen.get("universal"))

    # ---- 楼层 ----
    floor_obj: Dict[str, Any] = {"key": "未识别", "display": "未识别", "kind": "unknown", "source": ""}
    floor_candidates: List[Tuple[str, FloorMention, str]] = []  # (source, mention, raw_text)

    if fields.get("层数"):
        for m in parse_floor_mentions(fields["层数"]):
            floor_candidates.append(("图签层数字段", m, fields["层数"]))
    if title:
        for m in parse_floor_mentions(title):
            floor_candidates.append(("图名", m, title))
    if layout_name:
        for m in parse_floor_mentions(layout_name):
            floor_candidates.append(("布局名", m, layout_name))
    if file_name:
        for m in parse_floor_mentions(file_name):
            floor_candidates.append(("文件名", file_name, file_name))
    # 正文只在没有其它来源时兜底（避免说明文字里的“一层”干扰）
    if not floor_candidates and all_text:
        for m in parse_floor_mentions(all_text):
            floor_candidates.append(("正文", m, all_text[:120]))

    if floor_candidates:
        src, mention, _raw = floor_candidates[0]
        floor_obj = {"key": mention.key, "display": mention.display,
                     "kind": mention.kind, "source": src, "raw": mention.raw}
        reasoning.append(
            f"⑤ 楼层判定：{mention.raw!r} → {mention.display}（来源：{src}；类型：{mention.kind}）"
        )
        # 多来源冲突
        for s2, m2, _ in floor_candidates[1:]:
            if m2.key != mention.key and not (m2.kind == "standard" and mention.kind == "range"):
                conflicts.append(f"楼层来源不一致：{src}={mention.display} vs {s2}={m2.display}")
        # 标准层 → 楼层表展开
        if mention.kind == "standard":
            table = _floor_table_standard(all_text)
            if table:
                floor_obj["standard_range"] = table["range"]
                reasoning.append(f"⑤-1 楼层表线索：标准层对应 {table['range']}（{table['raw']!r}）")
        if mention.kind == "range":
            reasoning.append(f"⑤-1 区间楼层：该图覆盖 {mention.display} 的同一布置")
    else:
        # 推断
        if universal or element in {"总说明", "门窗", "节点"} or type_code in {
            "arch_window_door", "arch_general_notes", "struct_general_notes",
            "plumb_general_notes", "elec_general_notes", "hvac_general_notes",
        }:
            floor_obj = {"key": "通用", "display": "通用（不区分楼层）", "kind": "universal", "source": "规则推断"}
            reasoning.append("⑤ 楼层判定：总说明/通用详图，不区分楼层 → 通用")
        elif re.search(r"系统图|原理图|系统示意图", compact((title or "") + " " + (drawing_type or ""))) \
                or type_code == "generic_system":
            floor_obj = {"key": "通用", "display": "通用（不区分楼层）", "kind": "universal", "source": "图种推断"}
            reasoning.append("⑤ 楼层判定：系统图/原理图跨楼层表达，不按楼层出图 → 通用（推断）")
        elif element in {"基础", "桩", "承台"} or re.search(r"基础|桩|承台", drawing_type):
            floor_obj = {"key": "基础层", "display": "基础层", "kind": "foundation", "source": "图种推断"}
            reasoning.append("⑤ 楼层判定：图种属于基础/桩/承台 → 基础层（推断）")
        elif "屋面" in compact(title):
            floor_obj = {"key": "屋面层", "display": "屋面层", "kind": "roof", "source": "图名推断"}
            reasoning.append("⑤ 楼层判定：图名含“屋面” → 屋面层（推断）")
        else:
            reasoning.append("⑤ 楼层判定：图名/图签中未发现楼层词 → 未识别（需人工确认）")
            conflicts.append("未识别楼层")

    # ---- 图号 / 比例 / 楼号 / 标高 ----
    drawing_no = fields.get("图号", "")
    scale = fields.get("比例", "")
    if not scale and all_text:
        m = re.search(r"1\s*[:：]\s*\d{1,4}", all_text)
        if m:
            scale = m.group(0).replace(" ", "")
    building = _building(title + " " + " ".join(all_texts[:200]))
    elevations = _elevations(title + " " + " ".join(t for t in all_texts if re.search(r"[±+\-]?\d{1,3}\.\d{3}", t))[:20])

    # ---- 结构专业一致性校验 ----
    if discipline == "结构" and type_code.startswith("arch_"):
        conflicts.append("图种按建筑规则命中，但专业判定为结构")
    if discipline == "建筑" and re.search(r"配筋|平法|施工图", compact(title)) and "建筑" not in compact(title):
        conflicts.append("图名含“配筋/平法”结构特征，但专业判定为建筑")

    # ---- 置信度 ----
    conf = 0.40
    if title:
        conf += 0.20
    if chosen["source"] in ("图名", "图签图名"):
        conf += 0.15
    if fields.get("图名"):
        conf += 0.05
    if fields.get("图号") or fields.get("专业"):
        conf += 0.08
    if floor_obj["kind"] not in ("unknown",):
        conf += 0.07
    if chosen.get("code", "").startswith("generic"):
        conf -= 0.12
    if conflicts:
        conf -= 0.10 * min(len(conflicts), 3)
    conf = round(max(0.25, min(conf, 0.98)), 2)
    needs_review = conf < 0.65 or floor_obj["kind"] == "unknown" or any(
        c.startswith("楼层来源不一致") or c.startswith("专业判定接近") or c.startswith("图种候选接近")
        for c in conflicts
    )
    reasoning.append(
        f"⑥ 冲突检查：{'；'.join(conflicts) if conflicts else '未发现冲突'}；置信度={conf}（"
        f"{'高' if conf >= 0.85 else '中' if conf >= 0.65 else '低，需人工复核'}）"
    )

    return {
        "discipline": discipline or "未识别",
        "title": title or "",
        "drawing_type": drawing_type,
        "drawing_type_code": type_code,
        "element": element,
        "floor": floor_obj["display"],
        "floor_key": floor_obj["key"],
        "floor_kind": floor_obj["kind"],
        "floor_source": floor_obj["source"],
        "floor_sort": floor_sort_value(floor_obj["key"]),
        "floor_standard_range": floor_obj.get("standard_range"),
        "building": building,
        "drawing_no": drawing_no,
        "scale": scale,
        "elevations": elevations,
        "fields": fields,
        "confidence": conf,
        "needs_review": bool(needs_review),
        "conflicts": conflicts,
        "reasoning": reasoning,
        "source": source_label,
    }


# ---------------------------------------------------------------------------
# 五、便捷入口：只给一段文字（用于 PDF / MCP classify_text）
# ---------------------------------------------------------------------------

def classify_text(text: str, file_name: str = "", layout_name: str = "",
                  layers: Optional[List[str]] = None) -> Dict[str, Any]:
    """把一段文字（如 PDF 某页文字、图签文本）当作一张图来分类。"""
    items = [TextItem(text=line) for line in re.split(r"[\n\r]+", text or "") if line.strip()]
    return classify_fields(items, layers=layers or [], blocks=[],
                           layout_name=layout_name, file_name=file_name, source_label="text")


if __name__ == "__main__":  # 简单自测
    import json
    samples = [
        "一层梁配筋图 图号：结施-05 专业：结构 KL1(2) 300×600 Φ8@100/200(2)",
        "二层板配筋图 图号：结施-12 LB1 h=120 Φ8@150",
        "屋顶平面图 建施-10 1:100 坡度2%",
        "结构设计总说明 结施-01",
        "地下一层柱平法施工图 结施-03 KZ1 500×500",
        "2~11层剪力墙平法施工图 结施-08 YBZ1",
        "一层给水平面图 水施-04",
        "三层照明平面图 电施-07",
    ]
    for s in samples:
        r = classify_text(s)
        print(s, "=>", r["discipline"], r["floor"], r["drawing_type"], r["element"], r["confidence"])