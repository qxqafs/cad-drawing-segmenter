#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
civil_rules.py — 土建结构材料与配筋规则库（v2.8.0，规则单一来源）

依据公开规范/图集与广联达 GTJ 公开操作口径整理（不复制闭源软件代码）：
  - 《混凝土结构设计规范》GB 50010-2010（2015 年版）：混凝土强度等级 C15~C80、
    钢筋混凝土构件最低强度等级、保护层厚度与环境类别概念；
  - 《混凝土结构施工图平面整体表示方法制图规则和构造详图（现浇混凝土框架、剪力墙、
    梁、板）》22G101-1：柱平法（角筋 / B边中部筋 / H边中部筋 / 箍筋 / 节点区箍筋 /
    拉筋、复合箍肢数）、剪力墙平法（墙身表：编号 / 标高 / 墙厚 / 水平分布筋 /
    垂直分布筋 / 拉筋；YBZ/GBZ/AZ/DZ 边缘构件）、受拉钢筋基本锚固长度 lab / 抗震
    laE、保护层最小厚度、柱箍筋加密区 max(Hn/6, hc, 500) 等；
  - 广联达 GTJ 公开帮助与公开教学视频：柱属性（角筋、B边一侧中部筋、H边一侧中部筋、
    箍筋、节点区箍筋、拉筋）、剪力墙属性（水平分布钢筋、垂直分布钢筋、拉筋、
    拉筋布置方式：梅花/双向矩形）、柱大样识别流程、柱墙混凝土强度等级设置。

口径声明：
  1) 本模块是“参数化估算口径”的规则源，不是钢筋翻样下料软件；箍筋/拉筋弯钩按
     135° 弯钩 2×11.9d 估算，复合箍内肢按矩形内箍近似展开，梅花拉筋按双向网格
     根数×2 估算，均写入工程量公式，便于逐项复核。
  2) 图纸设计说明里的混凝土强度等级/抗渗等级/保护层/抗震等级优先；未注明时默认
     C30、HRB400、按非抗震 lab 取值，并标注来源为“默认值（需复核）”。
  3) 本模块不生成闭源 .GTJ/.GQI/.gfc2 文件；输出 CSV/XLSX/IFC 供 GTJ/GQI/Revit 导入。
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

RULES_VERSION = "2.8.0"
CODE_BASIS = "22G101-1 / GB50010-2010(2015年版) / 广联达GTJ公开帮助"

# ---------------------------------------------------------------------------
# 1. 混凝土强度等级、耐久性、种类
# ---------------------------------------------------------------------------
CONCRETE_GRADES: Tuple[str, ...] = tuple(f"C{n}" for n in range(15, 85, 5))
_GRADE_NUM_RE = re.compile(r"C(?:15|20|25|30|35|40|45|50|55|60|65|70|75|80)")
# 关键：前面不能是数字/字母（避免把柱纵筋 4C25 当成混凝土 C25），后面不能紧跟数字或 @
CONCRETE_TAG_RE = re.compile(
    r"(?<![0-9A-Za-z])C(?:15|20|25|30|35|40|45|50|55|60|65|70|75|80)"
    r"(?P<dur>\s*\(?\s*(?:(?:P\d{1,2})(?:\s*F\d{2,3})?|(?:F\d{2,3}))?\s*\)?)?"
    r"(?![0-9A-Za-z@])"
)

# 构件分类组（与 model_schema.CATEGORY_MAP 的 category 对齐）
CATEGORY_GROUPS: Dict[str, Tuple[str, ...]] = {
    "foundation": ("独立基础", "条形基础", "筏板基础", "承台"),
    "column": ("框架柱", "构造柱", "暗柱", "端柱"),
    "wall": ("剪力墙",),
    "beam": ("框架梁", "屋面框架梁", "非框架梁", "连梁", "圈梁", "过梁", "基础梁"),
    "slab": ("现浇板", "悬挑板"),
    "stair": ("楼梯",),
}
ALL_RC_CATEGORIES: Tuple[str, ...] = (
    CATEGORY_GROUPS["foundation"] + CATEGORY_GROUPS["column"] + CATEGORY_GROUPS["wall"]
    + CATEGORY_GROUPS["beam"] + CATEGORY_GROUPS["slab"] + CATEGORY_GROUPS["stair"]
)

# 目标别名 → (categories, 专指度, 展示名)
# 专指度：单一具体构件 6 > 组合构件 4 > 大类（柱/墙/梁/板/基础）3 > 未注明/其他 1
TARGET_ALIASES: Dict[str, Tuple[Tuple[str, ...], int, str]] = {
    "基础垫层": (("垫层",), 6, "基础垫层"),
    "独立基础": (("独立基础",), 6, "独立基础"),
    "条形基础": (("条形基础",), 6, "条形基础"),
    "筏板基础": (("筏板基础",), 6, "筏板基础"),
    "桩承台": (("承台",), 6, "桩承台"),
    "承台": (("承台",), 5, "承台"),
    "基础": (CATEGORY_GROUPS["foundation"], 3, "基础"),
    "桩": (("桩",), 5, "桩"),
    "框架柱": (("框架柱",), 6, "框架柱"),
    "构造柱": (("构造柱",), 6, "构造柱"),
    "暗柱": (("暗柱",), 6, "暗柱"),
    "端柱": (("端柱",), 6, "端柱"),
    "墙柱": (("剪力墙", "暗柱", "端柱"), 4, "墙柱（剪力墙/暗柱/端柱）"),
    "剪力墙": (("剪力墙",), 6, "剪力墙"),
    "砌体墙": (("砌体墙",), 6, "砌体墙（不适用混凝土等级）"),
    "砌体": (("砌体墙",), 5, "砌体"),
    "连梁": (("连梁",), 6, "连梁"),
    "圈梁": (("圈梁",), 6, "圈梁"),
    "过梁": (("过梁",), 6, "过梁"),
    "基础梁": (("基础梁",), 6, "基础梁"),
    "框架梁": (("框架梁", "屋面框架梁"), 5, "框架梁"),
    "非框架梁": (("非框架梁",), 6, "非框架梁"),
    "梁板": (CATEGORY_GROUPS["beam"] + CATEGORY_GROUPS["slab"], 4, "梁板"),
    "梁、板": (CATEGORY_GROUPS["beam"] + CATEGORY_GROUPS["slab"], 4, "梁、板"),
    "梁": (CATEGORY_GROUPS["beam"], 3, "梁"),
    "板": (CATEGORY_GROUPS["slab"], 3, "板"),
    "楼梯": (("楼梯",), 5, "楼梯"),
    "柱": (CATEGORY_GROUPS["column"], 3, "柱"),
    "墙": (CATEGORY_GROUPS["wall"], 3, "墙"),
    "其他": (ALL_RC_CATEGORIES, 1, "其他现浇构件"),
    "其余": (ALL_RC_CATEGORIES, 1, "其余现浇构件"),
    "未注明": (ALL_RC_CATEGORIES, 1, "未注明现浇构件"),
    "现浇构件": (ALL_RC_CATEGORIES, 1, "现浇构件"),
}
_ALIAS_KEYS_SORTED = sorted(TARGET_ALIASES.keys(), key=len, reverse=True)
_ALIAS_RE = re.compile("|".join(re.escape(k) for k in _ALIAS_KEYS_SORTED))


def normalize_concrete_grade(grade: str) -> str:
    g = str(grade or "").strip().upper().replace("砼", "C").replace(" ", "")
    m = _GRADE_NUM_RE.search(g)
    return m.group(0) if m else ""


def parse_concrete_tag(text: str) -> Optional[Dict[str, str]]:
    """从一段文本中提取混凝土强度等级标签（避免误匹配钢筋 4C25）。
    返回 {"grade","durability","raw"} 或 None。
    """
    m = CONCRETE_TAG_RE.search(str(text or ""))
    if not m:
        return None
    dur = re.sub(r"[\s()]", "", m.group("dur") or "")
    gm = _GRADE_NUM_RE.search(m.group(0))
    return {"grade": gm.group(0) if gm else "", "durability": dur, "raw": m.group(0).strip()}


def strip_concrete_tokens(text: str) -> Tuple[str, str, str]:
    """移除文本中的混凝土强度等级 tokens，返回 (清理后文本, grade, durability)。"""
    s0 = str(text or "")
    found_grade, found_dur = "", ""
    parts: List[str] = []
    last = 0
    for m in CONCRETE_TAG_RE.finditer(s0):
        if not found_grade:
            # 取 match 中 Cxx 部分
            gm = _GRADE_NUM_RE.search(m.group(0))
            found_grade = gm.group(0) if gm else ""
            found_dur = re.sub(r"[\s()]", "", m.group("dur") or "")
        parts.append(s0[last:m.start()])
        parts.append(" ")
        last = m.end()
    parts.append(s0[last:])
    return " ".join("".join(parts).split()), found_grade, found_dur


def _storey_token_ids(token: str, storeys: Sequence[Dict[str, Any]]) -> List[str]:
    """把单个楼层 token（如 1~2层 / 基础层 / 屋面 / 4层及以上）映射成 storey id 列表。
    返回 [] 表示无法判断（调用方当作无楼层限制）；返回 ["*"] 表示全部楼层。
    """
    t = str(token or "").strip().replace(" ", "").replace("：", "").replace(":", "")
    if not t:
        return []
    ids = [str(s.get("id")) for s in storeys]
    numeric = sorted(int(x) for x in ids if x.isdigit())
    # 兼容 "F1/F2/..." 形式的楼层 id：按数字序映射到实际存在的 id
    f_map = {int(x[1:]): x for x in ids if re.fullmatch(r"F\d{1,2}", x, re.I)}

    def _range_ids(lo: int, hi: int) -> List[str]:
        if numeric:
            return [str(x) for x in numeric if lo <= x <= hi]
        return [f_map[k] for k in sorted(f_map) if lo <= k <= hi]

    def _ge_ids(lo: int) -> List[str]:
        if numeric:
            return [str(x) for x in numeric if x >= lo]
        return [f_map[k] for k in sorted(f_map) if k >= lo]

    def _le_ids(hi: int) -> List[str]:
        if numeric:
            return [str(x) for x in numeric if x <= hi]
        return [f_map[k] for k in sorted(f_map) if k <= hi]
    # 先去掉尾部“的/结构/构件/：”等
    t = re.sub(r"(?:的)?(?:结构|构件|部位|以上|以下|及以上|及以下|层)+$", "", t)
    range_sep = r"[~～\-—–至到]"
    m = re.match(rf"^(基础层?|基础|屋面层?|屋面|屋顶|RF|\d{{1,2}})(?:层|F)?(?:{range_sep}(\d{{1,2}}))?(?:层|F)?$", t, re.I)
    if m:
        a = m.group(1).upper()
        b = m.group(2)
        if b:
            if a.isdigit():
                lo, hi = int(a), int(b)
                return _range_ids(lo, hi)
            if a.startswith("基础"):
                return ["BASE"] + _range_ids(1, int(b))
        if a.startswith("基础"):
            return ["BASE"]
        if "屋面" in a or "屋顶" in a or a == "RF":
            return ["RF"]
        if a.isdigit():
            return _range_ids(int(a), int(a))
    m2 = re.match(r"^(\d{1,2})(?:层|F)?(?:及以上|以上|\+)$", t, re.I)
    if m2:
        lo = int(m2.group(1))
        return _ge_ids(lo) + (["RF"] if any(x == "RF" for x in ids) else [])
    m3 = re.match(r"^(\d{1,2})(?:层|F)?(?:及以下|以下|-)$", t, re.I)
    if m3:
        hi = int(m3.group(1))
        return _le_ids(hi)
    return []


def _extract_storey_spec(prefix: str, storeys: Sequence[Dict[str, Any]]) -> Tuple[List[str], str]:
    """从目标词前的文字中提取楼层范围（如“1~2层：”“3层及以上”“基础层”）。"""
    p = str(prefix or "").strip()
    if not p:
        return [], ""
    # 取最后一个冒号/逗号后的片段，或整段
    tail = re.split(r"[：:，,；;。]", p)[-1]
    tail = tail.strip()
    if not tail:
        return [], ""
    # 查找带楼层关键词的片段
    m = re.search(r"((?:基础层?|屋面层?|屋顶|RF|B1|\d{1,2}\s*(?:层|F)?)\s*(?:[~～\-—–至到]\s*\d{1,2}\s*(?:层|F)?)?(?:\s*(?:及以上|以上|及以下|以下))?)", tail, re.I)
    if not m:
        return [], ""
    tok = re.sub(r"\s+", "", m.group(1))
    # 单独的“1”可能只是数字，不含“层/F/基础/屋面”则不认
    if re.match(r"^\d{1,2}$", tok) and "层" not in tail[: m.end()] and not re.search(r"\dF", tail, re.I):
        return [], ""
    ids = _storey_token_ids(tok, storeys)
    if not ids and re.fullmatch(r"\d{1,2}", tok) and ("层" in tail[m.end():m.end() + 2] or re.search(r"\d\s*层", tail, re.I)):
        ids = [str(int(tok))]
    return ids, tok


def _resolve_alias_target(alias: str) -> Tuple[Tuple[str, ...], int, str]:
    if alias in TARGET_ALIASES:
        return TARGET_ALIASES[alias]
    return ((), 0, alias)


def _extract_aliases(segment: str) -> List[Tuple[str, int, int]]:
    """在 segment 中按出现顺序找构件目标别名，返回 [(alias,start,end)]，去重相邻重复。"""
    out: List[Tuple[str, int, int]] = []
    for m in _ALIAS_RE.finditer(segment):
        a = m.group(0)
        # 过滤“混凝土强度等级”等误认（别名不会命中这些词）
        if out and out[-1][0] == a:
            continue
        out.append((a, m.start(), m.end()))
    return out


def _split_sentences(text: str) -> List[str]:
    t = str(text or "").replace("\u3000", " ")
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return []
    return [x.strip() for x in re.split(r"[；;。\n]", t) if x.strip()]


def _detect_table_columns(text: str) -> Optional[List[str]]:
    """检测表头行：包含“楼层”且至少含 2 个构件目标列名。"""
    if "楼层" not in text:
        return None
    # 从“楼层”之后开始找别名
    pos = text.find("楼层") + 2
    tail = text[pos:]
    cols: List[str] = []
    for m in _ALIAS_RE.finditer(tail):
        a = m.group(0)
        if a in {"层", "层高", "标高", "其他", "其余", "未注明"}:
            continue
        if a not in cols:
            cols.append(a)
    return cols if len(cols) >= 2 else None


def parse_concrete_notes(texts: Iterable[str], storeys: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """解析结构设计总说明/楼层混凝土强度等级表中的混凝土等级规则。

    支持：
      - 文字说明：“基础垫层C20，基础C35，构造柱、圈梁、过梁C25，墙柱C40，梁板C30”；
      - 按层说明：“1~2层：墙柱C40，梁板C30，楼梯C25；3层及以上：墙柱C35...”；
      - 表格行：表头“楼层 墙柱 梁板 楼梯”后跟“1~2 C40 C30 C25”；
      - 抗渗/抗冻：“C35 P8”“C30 F200”；
      - 混凝土种类：“预拌混凝土/商品混凝土/现场搅拌/预制构件”。
    返回 rules_doc（供 resolve_concrete / resolve_cover / GTJ 导出使用）。
    """
    texts_list = [str(t or "") for t in texts if str(t or "").strip()]
    joined = " ".join(texts_list)
    mix = ""
    if any(k in joined for k in ("预拌混凝土", "商品混凝土", "商砼")):
        mix = "预拌混凝土（商品混凝土）"
    elif "现场搅拌" in joined:
        mix = "现场搅拌混凝土"
    concrete_type = "预制混凝土" if any(k in joined for k in ("预制柱", "预制墙", "预制梁", "预制板", "预制楼梯", "装配式")) and "现浇" not in joined else "现浇混凝土"
    # 抗震等级（用于 laE 查表；无则按非抗震 lab）
    seismic = ""
    sm = re.search(r"抗震等级(?:为|：|:)?\s*(特一级|一级|二级|三级|四级)", joined)
    if sm:
        seismic = sm.group(1)
    else:
        sm2 = re.search(r"(特一级|一级|二级|三级|四级)\s*抗震(?:等级)?", joined)
        if sm2:
            seismic = sm2.group(1)

    rules: List[Dict[str, Any]] = []
    seen_keys = set()
    order = 0

    def add_rule(alias_list: List[str], grade: str, durability: str, storey_ids: List[str],
                 storey_spec: str, source: str, table: bool = False) -> None:
        nonlocal order
        cats: List[str] = []
        spec = 0
        labels: List[str] = []
        for a in alias_list:
            cs, sp, lb = _resolve_alias_target(a)
            for c in cs:
                if c not in cats:
                    cats.append(c)
            spec = max(spec, sp)
            if lb not in labels:
                labels.append(lb)
        if not cats:
            return
        grade = normalize_concrete_grade(grade)
        if not grade:
            return
        key = (tuple(cats), grade, durability, tuple(storey_ids or []), spec)
        if key in seen_keys:
            return
        seen_keys.add(key)
        order += 1
        rules.append({
            "categories": cats,
            "alias": "/".join(labels),
            "grade": grade,
            "durability": durability or "",
            "storeys": storey_ids or [],
            "storey_spec": storey_spec or "全部楼层",
            "specificity": spec,
            "concrete_type": concrete_type,
            "mix": mix,
            "source": source[:200],
            "table": table,
            "order": order,
        })

    # --- 表格解析：按文本项顺序，识别表头后的数据行 ---
    table_cols: Optional[List[str]] = None
    table_rows: List[Dict[str, Any]] = []
    table_gap = 0
    for raw_txt in texts_list:
        txt = re.sub(r"\s+", " ", raw_txt).strip()
        hdr = _detect_table_columns(txt)
        if hdr:
            table_cols = hdr
            table_gap = 0
            continue
        if table_cols:
            # 数据行以楼层 token 开头，后跟 1..n 个混凝土等级
            if CONCRETE_TAG_RE.search(txt) and not re.search(r"设计说明|说明：|注：|备注", txt[:12]):
                # 截到第一个混凝土等级前为楼层段
                first = CONCRETE_TAG_RE.search(txt)
                prefix = txt[:first.start()].strip()
                # 支持“1~2层 C40 C30 C25”或“1~2 C40 C30 C25”
                parts = prefix.split()
                stok = parts[0] if parts else ""
                ids = _storey_token_ids(stok, storeys)
                if ids or re.fullmatch(r"(?:基础层?|屋面层?|RF|\d{1,2}(?:[~～\-—–至到]\d{1,2})?(?:层|F)?)", stok, re.I):
                    tags = [m.group(0) for m in CONCRETE_TAG_RE.finditer(txt)]
                    grades = []
                    for tg in tags:
                        gm = _GRADE_NUM_RE.search(tg)
                        dm = re.search(r"((?:P\d{1,2})?(?:F\d{2,3})?)", tg[gm.end():] if gm else "")
                        grades.append((gm.group(0) if gm else "", (dm.group(1) if dm else "").replace("P", "P") if dm else ""))
                    for i, alias in enumerate(table_cols):
                        if i >= len(grades) or not grades[i][0]:
                            break
                        add_rule([alias], grades[i][0], grades[i][1], ids, stok, f"混凝土强度等级表：{stok} {' '.join(x[0] for x in grades)}", table=True)
                        table_rows.append({"storey_spec": stok, "target": TARGET_ALIASES.get(alias, ((), 0, alias))[2],
                                           "grade": grades[i][0], "durability": grades[i][1]})
                    table_gap = 0
                    continue
            table_gap += 1
            if table_gap >= 2:
                table_cols = None

    # --- 文字说明解析（含按层说明） ---
    # 先按分句，再在每个分句里按混凝土标签切段，回溯同一段内的目标词
    for raw_txt in texts_list:
        for sent in _split_sentences(raw_txt):
            if not CONCRETE_TAG_RE.search(sent):
                continue
            # 跳过纯表格数据行（已处理）
            if table_cols and re.match(r"^(?:基础层?|屋面层?|RF|\d{1,2}(?:[~～\-—–至到]\d{1,2})?(?:层|F)?)\s+C\d", sent, re.I):
                continue
            prev_end = 0
            for tag_m in CONCRETE_TAG_RE.finditer(sent):
                gm = _GRADE_NUM_RE.search(tag_m.group(0))
                grade = gm.group(0) if gm else ""
                if not grade:
                    continue
                dur = re.sub(r"[\s()]", "", tag_m.group("dur") or "")
                seg = sent[prev_end:tag_m.start()]
                prev_end = tag_m.end()
                # 目标别名出现在 seg 中；若有多个，取靠后的连续构件列表
                aliases = _extract_aliases(seg)
                if not aliases:
                    continue
                # 仅保留距离 tag 较近的一组（防止把前半句“基础垫层C20，基础C30”以前的词带入；
                # prev_end 已经切掉前一个等级，因此 seg 通常就是当前构件列表）
                # 若 seg 内出现“基础垫层”等，全部纳入，但过滤被更长别名包含的短别名
                names = [a[0] for a in aliases]
                filtered: List[str] = []
                for a in names:
                    if a in {"柱", "墙", "梁", "板", "基础", "楼梯"}:
                        # 若 seg 中已经包含更具体的同义别名（如“框架柱”“剪力墙”“梁板”），避免重复泛化
                        specific = {
                            "柱": ("框架柱", "构造柱", "暗柱", "端柱", "墙柱"),
                            "墙": ("剪力墙", "墙柱", "砌体墙"),
                            "梁": ("框架梁", "连梁", "圈梁", "过梁", "基础梁", "梁板", "梁、板"),
                            "板": ("现浇板", "悬挑板", "梁板", "梁、板", "板"),
                            "基础": ("基础垫层", "独立基础", "条形基础", "筏板基础", "桩承台", "承台"),
                            "楼梯": (),
                        }.get(a, ())
                        if any(s in names for s in specific if s != a):
                            continue
                    if a not in filtered:
                        filtered.append(a)
                if not filtered:
                    continue
                # 楼层范围：看第一个别名之前的文字
                first_alias_start = aliases[0][1]
                prefix = seg[:first_alias_start]
                storey_ids, storey_spec = _extract_storey_spec(prefix, storeys)
                # 特殊情况：seg 形如“1~2层 墙柱”且 alias 前面没有冒号
                if not storey_ids and re.search(r"\d\s*(?:层|F)", prefix, re.I):
                    storey_ids, storey_spec = _extract_storey_spec(prefix + " ", storeys)
                # 若文本明确“所有楼层/各层”，storey_ids 保持空=全部楼层
                add_rule(filtered, grade, dur, storey_ids, storey_spec, sent)

    # 默认等级：若说明中有“未注明/其他/其余”则取其等级，否则 C30
    default_grade = "C30"
    wildcard = [r for r in rules if r["specificity"] <= 1 and not r["storeys"]]
    if wildcard:
        default_grade = wildcard[-1]["grade"]
    # 若说明中有“所有/未注明现浇构件”等但无目标别名（如“其余未注明构件均采用C30”），兜底扫 C 等级
    if not rules:
        # 仅当文本里出现明确的“混凝土强度等级”句子时才采信
        for raw_txt in texts_list:
            if "混凝土" in raw_txt and ("强度等级" in raw_txt or "标号" in raw_txt):
                tm = CONCRETE_TAG_RE.search(raw_txt)
                if tm:
                    gm = _GRADE_NUM_RE.search(tm.group(0))
                    if gm:
                        default_grade = gm.group(0)
                        break

    rules.sort(key=lambda r: (r["order"],))
    return {
        "version": RULES_VERSION,
        "code_basis": CODE_BASIS,
        "default_grade": default_grade,
        "concrete_type": concrete_type,
        "mix": mix,
        "seismic_level": seismic,
        "rules": rules,
        "table_rows": table_rows,
        "sources": [t[:240] for t in texts_list if CONCRETE_TAG_RE.search(t) or "混凝土" in t][:20],
    }


def resolve_concrete(category: str, kind: str, storey_id: str, explicit_grade: str = "",
                     rules_doc: Optional[Dict[str, Any]] = None,
                     explicit_durability: str = "") -> Dict[str, Any]:
    """按优先级解析构件混凝土：原位显式 > 分层专项 > 构件专项 > 通用说明 > 默认 C30。"""
    if category == "砌体墙" or kind == "wall" and category == "砌体墙":
        return {"concrete_grade": "", "concrete_durability": "", "concrete_type": "砌体",
                "concrete_mix": "", "concrete_grade_source": "砌体墙不适用混凝土强度等级"}
    exp = normalize_concrete_grade(explicit_grade)
    rd = rules_doc or {}
    if exp:
        return {"concrete_grade": exp, "concrete_durability": explicit_durability or "",
                "concrete_type": rd.get("concrete_type", "现浇混凝土"),
                "concrete_mix": rd.get("mix", ""),
                "concrete_grade_source": "构件原位标注"}
    best: Optional[Dict[str, Any]] = None
    best_key = (-1, 0, -1)
    for r in rd.get("rules") or []:
        cats = r.get("categories") or []
        if category not in cats and kind not in cats:
            continue
        storeys = r.get("storeys") or []
        if storeys and str(storey_id) not in storeys:
            continue
        # 优先级：(1) 专指度——如“圈梁/过梁C25”专指度6 高于“梁板C30”组合4；
        # (2) 同专指度时有明确楼层范围的规则优先（如分层表“3~4层 墙柱C35”高于通用“墙柱C40”）；
        # (3) 后出现规则优先。
        key = (int(r.get("specificity") or 0), 1 if storeys else 0, int(r.get("order", 0) or 0))
        if key > best_key:
            best = r
            best_key = key
    if best is not None:
        src = f"{best.get('storey_spec', '全部楼层')}·{best.get('alias', '')}（{best.get('source', '')[:80]}）"
        return {"concrete_grade": best["grade"], "concrete_durability": best.get("durability", ""),
                "concrete_type": best.get("concrete_type", rd.get("concrete_type", "现浇混凝土")),
                "concrete_mix": best.get("mix") or rd.get("mix", ""),
                "concrete_grade_source": src}
    return {"concrete_grade": rd.get("default_grade", "C30"), "concrete_durability": "",
            "concrete_type": rd.get("concrete_type", "现浇混凝土"),
            "concrete_mix": rd.get("mix", ""),
            "concrete_grade_source": "默认值（图纸未注明具体强度等级，按 C30，需复核）"}


# ---------------------------------------------------------------------------
# 2. 保护层厚度（设计说明解析 + 22G101/GB50010 常用最小值参考）
# ---------------------------------------------------------------------------
def parse_cover_notes(texts: Iterable[str]) -> List[Dict[str, Any]]:
    """解析结构说明里的保护层厚度，例如“保护层厚度：基础40mm，柱20mm，梁板20mm”。"""
    out: List[Dict[str, Any]] = []
    for raw_txt in texts:
        txt = str(raw_txt or "")
        if "保护层" not in txt:
            continue
        for clause in re.split(r"[，,；;。\n]", txt):
            if "保护层" not in clause and not re.search(r"(?:柱|梁|板|墙|基础)\s*\d{2,3}\s*mm", clause):
                continue
            for m in re.finditer(r"([\u4e00-\u9fa5A-Za-z、/]{1,16}?)\s*(?:保护层)?(?:厚度)?\s*(?:为|：|:|=)?\s*(\d{2,3})\s*mm", clause):
                pre, val = m.group(1), int(m.group(2))
                aliases = [a for a in _ALIAS_RE.findall(pre)]
                if not aliases:
                    continue
                for a in aliases:
                    cats, sp, lb = _resolve_alias_target(a)
                    for c in cats:
                        if not any(x["category"] == c and x["mm"] == val for x in out):
                            out.append({"category": c, "mm": val, "source": clause.strip()[:120]})
    return out


def resolve_cover(category: str, kind: str, rules_doc: Optional[Dict[str, Any]],
                  default_mm: int = 25) -> Tuple[int, str]:
    rd = rules_doc or {}
    for r in rd.get("cover_rules") or []:
        if r.get("category") == category:
            return int(r["mm"]), r.get("source", "结构说明保护层")
    return int(default_mm), "默认值（设置 concrete_cover_mm，需按结构说明复核）"


# ---------------------------------------------------------------------------
# 3. 钢筋牌号、锚固/搭接长度与保护层参考表（22G101-1 / GB50010）
# ---------------------------------------------------------------------------
GRADE_SYMBOL: Dict[str, str] = {
    "A": "HPB300", "Φ": "HPB300", "φ": "HPB300", "Ø": "HPB300",
    "B": "HRB335", "C": "HRB400", "D": "HRB500", "E": "HRB400E",
    "HPB300": "HPB300", "HRB335": "HRB335", "HRB400": "HRB400",
    "HRB400E": "HRB400E", "HRB500": "HRB500", "HRB500E": "HRB500E",
}
STEEL_BASE = {"HPB300": "HPB300", "HRB335": "HRB335", "HRB400": "HRB400", "HRB400E": "HRB400",
              "HRB500": "HRB500", "HRB500E": "HRB500"}

# 22G101-1 表 受拉钢筋基本锚固长度 lab（d≤25；单位 d）
# 缺项时按相邻等级插值/向下取保守值；表中未覆盖的 C65~C80 按 C60 取值。
LAB_TABLE: Dict[str, Dict[str, int]] = {
    "HPB300": {"C20": 39, "C25": 34, "C30": 30, "C35": 28, "C40": 25, "C45": 24, "C50": 23,
               "C55": 22, "C60": 21, "C65": 21, "C70": 21, "C75": 21, "C80": 21},
    "HRB335": {"C20": 38, "C25": 33, "C30": 29, "C35": 27, "C40": 25, "C45": 24, "C50": 23,
               "C55": 22, "C60": 21, "C65": 21, "C70": 21, "C75": 21, "C80": 21},
    "HRB400": {"C20": 46, "C25": 40, "C30": 35, "C35": 32, "C40": 29, "C45": 28, "C50": 27,
               "C55": 26, "C60": 25, "C65": 25, "C70": 25, "C75": 25, "C80": 25},
    "HRB500": {"C20": 55, "C25": 48, "C30": 43, "C35": 39, "C40": 36, "C45": 34, "C50": 32,
               "C55": 31, "C60": 30, "C65": 30, "C70": 30, "C75": 30, "C80": 30},
}
# d>25 的 lab 增量（22G101-1：HRB400 常用 +3~4d；HRB500 按同规则 +4~5d，导出时以图集原表复核）
LAB_GT25_TABLE: Dict[str, Dict[str, int]] = {
    "HRB400": {"C30": 39, "C35": 35, "C40": 32, "C45": 31, "C50": 30, "C55": 29, "C60": 28},
    "HRB500": {"C30": 47, "C35": 43, "C40": 39, "C45": 37, "C50": 35, "C55": 34, "C60": 33},
}
SEISMIC_FACTOR = {"特一级": 1.15, "一级": 1.15, "二级": 1.15, "三级": 1.05, "四级": 1.0, "": 1.0}
LAP_ZETA = {"25": 1.2, "50": 1.4, "100": 1.6}

# 22G101-1 / GB50010 常用最小保护层厚度参考（环境类别 I / IIa；单位 mm；实际以设计说明为准）
COVER_REFERENCE = {
    "板/墙（I类）": 15, "板/墙（IIa类）": 20,
    "梁/柱（I类）": 20, "梁/柱（IIa类）": 25,
    "基础底面（有垫层）": 40, "基础底面（无垫层）": 70,
    "防水迎水面": 50,
    "说明": "混凝土强度等级≤C25时，最小保护层厚度按规范增加5mm；本插件默认按设置值25mm或结构说明解析值。",
}


def normalize_steel_grade(sym_or_grade: str) -> str:
    s = str(sym_or_grade or "").strip()
    if not s:
        return "HRB400"
    if s in GRADE_SYMBOL:
        return GRADE_SYMBOL[s]
    up = s.upper().replace(" ", "")
    if up in GRADE_SYMBOL:
        return GRADE_SYMBOL[up]
    if up.startswith("HPB"):
        return "HPB300" if "300" in up else up
    if up.startswith("HRB400E") or up == "E":
        return "HRB400E"
    if up.startswith("HRB400"):
        return "HRB400"
    if up.startswith("HRB500E") or up == "D":
        return "HRB500E"
    if up.startswith("HRB500"):
        return "HRB500"
    if up.startswith("HRB335") or up == "B":
        return "HRB335"
    return "HRB400"


def anchorage_factor(concrete_grade: str, steel_grade: str = "HRB400", diameter_mm: float = 25.0,
                     seismic_level: str = "", settings: Optional[Dict[str, Any]] = None) -> int:
    """按 22G101-1 查表返回受拉钢筋锚固长度系数（单位 d，取整）。
    - 无抗震等级时取 lab；有抗震等级时 laE = ζaE·lab（1/2级 1.15，3级 1.05，4级 1.00）；
    - d>25 时 HRB400/HRB500 查 d>25 表（其余等级保守按 d≤25）。
    - 若 settings["bar_anchor_mode"]=="fixed" 则尊重手工设置的 bar_anchor_factor。
    """
    settings = settings or {}
    if settings.get("bar_anchor_mode") == "fixed":
        return int(settings.get("bar_anchor_factor", 35))
    grade = normalize_concrete_grade(concrete_grade) or "C30"
    steel = STEEL_BASE.get(normalize_steel_grade(steel_grade), "HRB400")
    table = LAB_TABLE.get(steel, LAB_TABLE["HRB400"])
    # 找不超过当前等级的最近表项（C15 默认按 C20；C65~C80 已在表内）
    keys = sorted(table.keys(), key=lambda x: int(x[1:]))
    num = int(grade[1:])
    factor = table["C20"]
    for k in keys:
        if num >= int(k[1:]):
            factor = table[k]
    if float(diameter_mm) > 25:
        gt = LAB_GT25_TABLE.get(steel)
        if gt:
            f2 = None
            for k in sorted(gt.keys(), key=lambda x: int(x[1:])):
                if num >= int(k[1:]):
                    f2 = gt[k]
            if f2:
                factor = f2
        else:
            factor += 3
    sf = SEISMIC_FACTOR.get(str(seismic_level or "").strip(), 1.0)
    if sf != 1.0:
        factor = int(factor * sf + 0.5)
    return int(factor)


def lap_factor(concrete_grade: str, steel_grade: str = "HRB400", diameter_mm: float = 25.0,
               seismic_level: str = "", joint_percent: int = 50,
               settings: Optional[Dict[str, Any]] = None) -> int:
    """纵向受拉钢筋搭接长度 ll = ζl·la（参考值，不直接计入默认工程量）。"""
    la = anchorage_factor(concrete_grade, steel_grade, diameter_mm, seismic_level, settings)
    key = min((25, 50, 100), key=lambda k: abs(k - int(joint_percent or 50)))
    return int(math.ceil(la * LAP_ZETA[str(key)]))


# ---------------------------------------------------------------------------
# 4. 钢筋标注解析（柱平法 / 墙身表 / 梁板通用）
# ---------------------------------------------------------------------------
BAR_GROUP_RE = re.compile(r"(?<![0-9A-Za-z])(\d+)\s*([A-EΦφØ])\s*(\d+(?:\.\d+)?)")
# 统一 token：C8@100/200(2) / C10@100/200(4×4) / C6@600×600(梅花) / C6@400
BAR_TOKEN_RE = re.compile(
    r"(?<![0-9A-Za-z])(?P<sym>[A-EΦφØ])\s*(?P<dia>\d+(?:\.\d+)?)\s*@\s*"
    r"(?P<s1>\d+(?:\.\d+)?)"
    r"(?:(?:\s*/\s*(?P<s2>\d+(?:\.\d+)?))|(?:\s*[×xX*]\s*(?P<sy>\d+(?:\.\d+)?)))?"
    r"(?:\s*\(\s*(?P<layout1>梅花|矩形|双向)\s*\)|\s*(?P<layout2>梅花|矩形|双向))?"
    r"(?:\s*\(\s*(?P<legs>\d+)(?:\s*[×xX*]\s*(?P<legs2>\d+))?\s*\))?"
    , re.I,
)


def _norm_rebar_text(text: str) -> str:
    s = str(text or "")
    s = s.replace("％", "%").replace("－", "-").replace("＋", "+").replace("／", "/")
    s = s.replace("，", " ").replace("；", " ").replace(";", " ")
    s = s.replace("（", "(").replace("）", ")").replace("：", ":")
    for a, b in (("Φ", "C"), ("φ", "C"), ("Ф", "C"), ("Ø", "C")):
        # 仅替换钢筋符号 Φ/φ 为 C 前保留：先转大写 C；后续用 normalize_steel_grade 识别 A 等
        s = s.replace(a, "C")
    return s


def parse_bar_groups(text: Optional[str]) -> List[Dict[str, Any]]:
    """解析 `4C25+2C20` / `12C25` 形式的钢筋组列表。"""
    if not text:
        return []
    s = _norm_rebar_text(str(text)).upper()
    out: List[Dict[str, Any]] = []
    for m in BAR_GROUP_RE.finditer(s):
        cnt = int(m.group(1))
        sym = m.group(2).upper()
        dia = float(m.group(3))
        if cnt <= 0 or dia <= 0:
            continue
        out.append({"count": cnt, "diameter_mm": dia, "grade": normalize_steel_grade(sym),
                    "raw": m.group(0)})
    return out


def aggregate_bar_groups(groups: Sequence[Dict[str, Any]]) -> str:
    """把钢筋组按 (牌号, 直径) 合并成 `4C25+8C22` 文本（保持首次出现顺序）。"""
    order: List[Tuple[str, float]] = []
    counts: Dict[Tuple[str, float], int] = {}
    for g in groups:
        key = (g["grade"], float(g["diameter_mm"]))
        if key not in counts:
            counts[key] = 0
            order.append(key)
        counts[key] += int(g["count"])
    parts = []
    for grade, dia in order:
        sym = {"HPB300": "A", "HRB335": "B", "HRB400": "C", "HRB400E": "E", "HRB500": "D", "HRB500E": "D"}.get(grade, "C")
        dstr = f"{dia:g}"
        parts.append(f"{counts[(grade, dia)]}{sym}{dstr}")
    return "+".join(parts)


def parse_stirrup_spec(text: Optional[str]) -> Optional[Dict[str, Any]]:
    """解析箍筋 `C8@100/200(2)`、`C10@100/200(4×4)`、`C6@100(3)`，兼容 135° 弯钩。
    返回字段：grade,diameter_mm,spacing_dense_mm,spacing_normal_mm,legs,legs_b,legs_h,
    stirrup_type,raw。
    """
    if not text:
        return None
    s = _norm_rebar_text(str(text))
    m = BAR_TOKEN_RE.search(s)
    if not m:
        return None
    sym = m.group("sym").upper()
    dia = float(m.group("dia"))
    s1 = float(m.group("s1"))
    s2 = float(m.group("s2")) if m.group("s2") else s1
    legs_raw = m.group("legs")
    legs2_raw = m.group("legs2")
    if legs_raw and legs2_raw:
        lb, lh = int(legs_raw), int(legs2_raw)
        legs = max(lb, lh)
        stype = f"复合箍筋（{lb}×{lh}）"
    elif legs_raw:
        legs = int(legs_raw)
        lb, lh = legs, None
        stype = f"{legs}肢箍筋"
    else:
        legs, lb, lh = 2, 2, None
        stype = "2肢箍筋（默认）"
    return {
        "raw": m.group(0).strip(),
        "grade": normalize_steel_grade(sym),
        "diameter_mm": dia,
        "spacing_dense_mm": s1,
        "spacing_normal_mm": s2,
        "legs": legs,
        "legs_b": lb,
        "legs_h": lh,
        "stirrup_type": stype,
        "hook_deg": 135,
    }


def parse_tie_spec(text: Optional[str]) -> Optional[Dict[str, Any]]:
    """解析拉筋 `C6@600×600(梅花)` / `C8@400×400(双向)` / `C6@400`。"""
    if not text:
        return None
    s = _norm_rebar_text(str(text))
    m = BAR_TOKEN_RE.search(s)
    if not m:
        return None
    sym = m.group("sym").upper()
    dia = float(m.group("dia"))
    sx = float(m.group("s1"))
    sy = float(m.group("sy")) if m.group("sy") else (
        float(m.group("s2")) if m.group("s2") and not m.group("legs") else sx)
    layout_raw = (m.group("layout1") or m.group("layout2") or "").strip()
    if "梅花" in layout_raw:
        layout = "梅花布置"
        factor = 2.0
    elif layout_raw in ("矩形", "双向"):
        layout = "矩形/双向布置"
        factor = 1.0
    else:
        layout = "未注明（默认按矩形/双向，需按图纸核对）"
        factor = 1.0
    return {
        "raw": m.group(0).strip(),
        "grade": normalize_steel_grade(sym),
        "diameter_mm": dia,
        "spacing_x_mm": sx,
        "spacing_y_mm": sy,
        "layout": layout,
        "layout_factor": factor,
        "hook_deg": 135,
    }


def parse_column_rebar(text: str) -> Dict[str, Any]:
    """解析柱平法/柱表配筋标注（22G101-1 柱表字段）。

    支持示例：
      `4C25 C8@100/200(2)` → 全部纵筋 4C25 + 2肢箍
      `角筋4C25 B边2C22 H边2C22 箍筋C10@100/200(4×4) 拉筋C6@400`
      `8C25 C10@100/200(4×4)` → 全部纵筋 8C25 + 4×4 复合箍
      `4C25 2C22 2C20 C8@100/200(2)` → 依次解释为角筋/B边中部筋/H边中部筋
    返回的 `main` 为按全截面汇总后的纵筋（角筋 + B边每侧×2 + H边每侧×2），
    同时保留 `corner`/`b_side`/`h_side` 明细供 GTJ 属性与 IFC 布置使用。
    """
    clean, _cg, _dur = strip_concrete_tokens(str(text or ""))
    work = _norm_rebar_text(clean)
    rb: Dict[str, Any] = {}

    # 1) 先扫描并移除所有带 @ 的箍筋/拉筋/节点区箍筋 token
    tokens: List[Dict[str, Any]] = []
    for m in BAR_TOKEN_RE.finditer(work):
        before = work[max(0, m.start() - 12):m.start()]
        raw = m.group(0).strip()
        is_tie = bool(m.group("sy") or m.group("layout1") or m.group("layout2") or "拉筋" in before)
        is_joint = ("节点区" in before or "核心区" in before)
        if is_tie:
            sp = parse_tie_spec(raw) or {}
            sp["raw"] = raw
            tokens.append({"kind": "tie", "before": before, "raw": raw, "spec": sp})
        else:
            sp = parse_stirrup_spec(raw) or {}
            sp["raw"] = raw
            tokens.append({"kind": "joint_stirrup" if is_joint else "stirrup", "before": before, "raw": raw, "spec": sp})
    if tokens:
        # 记录每个 token 前的关键词，按出现顺序分配
        for tok in tokens:
            if tok["kind"] == "tie":
                if not rb.get("tie") or "拉筋" in tok["before"]:
                    rb["tie"] = tok["raw"]
                    rb["tie_spec"] = tok["spec"]
                if "拉筋" in tok["before"] and rb.get("stirrup") == tok["raw"]:
                    rb.pop("stirrup", None)
            elif tok["kind"] == "joint_stirrup":
                rb["joint_stirrup"] = tok["raw"]
                rb["joint_stirrup_spec"] = tok["spec"]
            else:
                # 若该箍筋前面紧邻“拉筋”，上面已区分；否则作为主箍筋
                if not rb.get("stirrup") or "箍筋" in tok["before"]:
                    rb["stirrup"] = tok["raw"]
                    rb["stirrup_spec"] = tok["spec"]
    work = BAR_TOKEN_RE.sub(" ", work)

    # 2) 提取带标签的纵筋字段并移除
    field_patterns = [
        ("main_all", r"(?:全部纵筋|纵筋)\s*(?::|=|为)?\s*(?P<bars>\d+[A-E]\d+(?:\s*\+\s*\d+[A-E]\d+)*)"),
        ("corner", r"角筋\s*(?::|=|为)?\s*(?P<bars>\d+[A-E]\d+(?:\s*\+\s*\d+[A-E]\d+)*)"),
        ("b_side", r"(?:B\s*边|B\s*侧|B\s*面)\s*(?:一侧)?\s*(?:中部筋|中部|筋)?\s*(?::|=|为)?\s*(?P<bars>\d+[A-E]\d+(?:\s*\+\s*\d+[A-E]\d+)*)"),
        ("h_side", r"(?:H\s*边|H\s*侧|H\s*面)\s*(?:一侧)?\s*(?:中部筋|中部|筋)?\s*(?::|=|为)?\s*(?P<bars>\d+[A-E]\d+(?:\s*\+\s*\d+[A-E]\d+)*)"),
    ]
    for key, pat in field_patterns:
        m = re.search(pat, work, re.I)
        if m:
            rb[key] = normalize_bar_text_simple(m.group("bars"))
            work = work[:m.start()] + " " + work[m.end():]

    # 3) 剩余无标签纵筋表达式：`4C25+2C20` 作为一个整体（全部纵筋），空格分隔才视为分组
    BAR_EXPR_RE = re.compile(r"\d+\s*[A-E]\s*\d+(?:\.\d+)?(?:\s*\+\s*\d+\s*[A-E]\s*\d+(?:\.\d+)?)*")
    rem_tokens = [normalize_bar_text_simple(x.group(0)) for x in BAR_EXPR_RE.finditer(work.upper())]
    if not rb.get("main_all"):
        if rb.get("corner") or rb.get("b_side") or rb.get("h_side"):
            for tok in rem_tokens:
                if not rb.get("corner"):
                    rb["corner"] = tok
                elif not rb.get("b_side"):
                    rb["b_side"] = tok
                elif not rb.get("h_side"):
                    rb["h_side"] = tok
        else:
            if len(rem_tokens) == 1:
                rb["main_all"] = rem_tokens[0]
            elif len(rem_tokens) == 3:
                rb["corner"], rb["b_side"], rb["h_side"] = rem_tokens
            elif len(rem_tokens) == 2:
                # 两个无标签纵筋 token：第一组按角筋、第二组按 B 边一侧中部筋（H 边未注明需复核）
                rb["corner"], rb["b_side"] = rem_tokens
            elif len(rem_tokens) >= 4:
                rb["corner"], rb["b_side"], rb["h_side"] = rem_tokens[0], rem_tokens[1], rem_tokens[2]
                rb["main_all"] = "+".join(rem_tokens)

    # 4) 汇总全截面纵筋
    layout_groups: List[Dict[str, Any]] = []
    detail: Dict[str, Any] = {}
    for key, mult in (("corner", 1), ("b_side", 2), ("h_side", 2)):
        gs = parse_bar_groups(rb.get(key))
        if gs:
            detail[key] = {"text": rb.get(key), "each_side_groups": [dict(g) for g in gs],
                           "multiplier": mult}
            for g in gs:
                g2 = dict(g); g2["count"] = g["count"] * mult
                layout_groups.append(g2)
    if layout_groups:
        rb["main"] = aggregate_bar_groups(layout_groups)
        rb["main_detail"] = detail
        rb.pop("main_all", None)
    else:
        rb["main"] = rb.get("main_all", "") or ""
        rb.pop("main_all", None)
        if rb["main"]:
            rb["main_detail"] = {"all": {"text": rb["main"], "groups": parse_bar_groups(rb["main"])}}

    # 5) 牌号汇总
    grades: List[str] = []
    for g in parse_bar_groups(rb.get("main")):
        if g["grade"] not in grades:
            grades.append(g["grade"])
    st = rb.get("stirrup_spec") or {}
    if st.get("grade") and st["grade"] not in grades:
        grades.append(st["grade"])
    ti = rb.get("tie_spec") or {}
    if ti.get("grade") and ti["grade"] not in grades:
        grades.append(ti["grade"])
    rb["bar_grades"] = grades
    rb["longitudinal_grade"] = parse_bar_groups(rb.get("main"))[0]["grade"] if parse_bar_groups(rb.get("main")) else ""
    rb["stirrup_grade"] = st.get("grade", "")
    rb["stirrup_diameter_mm"] = st.get("diameter_mm")
    rb["stirrup_spacing_dense_mm"] = st.get("spacing_dense_mm")
    rb["stirrup_spacing_normal_mm"] = st.get("spacing_normal_mm")
    rb["stirrup_legs"] = st.get("legs")
    rb["stirrup_legs_b"] = st.get("legs_b")
    rb["stirrup_legs_h"] = st.get("legs_h")
    rb["stirrup_type"] = st.get("stirrup_type", "")
    rb["tie_grade"] = ti.get("grade", "")
    rb["tie_diameter_mm"] = ti.get("diameter_mm")
    rb["tie_spacing_mm"] = ti.get("spacing_x_mm")
    rb["tie_layout"] = ti.get("layout", "")
    rb["stirrup"] = rb.get("stirrup", "")
    rb["tie"] = rb.get("tie", "")
    rb["joint_stirrup"] = rb.get("joint_stirrup", "")
    return rb


def normalize_bar_text_simple(text: str) -> str:
    """`4 C 25 + 2 C 20` → `4C25+2C20`。"""
    s = _norm_rebar_text(str(text or "")).upper().replace(" ", "")
    s = re.sub(r"(\d+)C(\d+(?:\.\d+)?)", lambda m: f"{int(m.group(1))}C{m.group(2)}", s)
    return s


def parse_wall_rebar(text: str) -> Dict[str, Any]:
    """解析剪力墙墙身表配筋：水平分布筋 / 竖向分布筋 / 拉筋 / 压墙筋。

    支持 `V:C10@200 H:C8@200 拉筋C6@600×600(梅花)`、`H C12@200 V C12@200`
    以及无标签顺序 `C12@200 C12@200 C6@600×600(梅花)`（依次按水平/竖向/拉筋）。
    """
    clean, _cg, _dur = strip_concrete_tokens(str(text or ""))
    work = _norm_rebar_text(clean)
    rb: Dict[str, Any] = {"faces": 2}

    # 拉筋：优先标签
    tie_raw = ""
    m_tie = re.search(r"(?:拉筋|T\s*:|R\s*:)\s*(?P<tok>[A-E]\s*\d+(?:\.\d+)?\s*@\s*\d+(?:\.\d+)?(?:\s*(?:[×xX*]|@)\s*\d+(?:\.\d+)?)?(?:\s*\(?\s*(?:梅花|矩形|双向)?\s*\)?)?)", work, re.I)
    if m_tie:
        tie_raw = m_tie.group("tok").strip()
        work = work[:m_tie.start()] + " " + work[m_tie.end():]
    # 水平 / 竖向分布筋（标签 H/V 或中文）
    h_raw = v_raw = ""
    m_h = re.search(r"(?:水平分布钢筋?|水平筋|(?<![A-Za-z])H)\s*[:=]?\s*(?P<tok>[A-E]\s*\d+(?:\.\d+)?\s*@\s*\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?)", work, re.I)
    if m_h:
        h_raw = m_h.group("tok").strip()
        work = work[:m_h.start()] + " " + work[m_h.end():]
    m_v = re.search(r"(?:竖向分布钢筋?|竖向筋|(?<![A-Za-z])V)\s*[:=]?\s*(?P<tok>[A-E]\s*\d+(?:\.\d+)?\s*@\s*\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?)", work, re.I)
    if m_v:
        v_raw = m_v.group("tok").strip()
        work = work[:m_v.start()] + " " + work[m_v.end():]
    # 压墙筋（纵筋，按根数×直径）
    m_p = re.search(r"(?:压墙筋|(?<![A-Za-z])P)\s*[:=]?\s*(?P<tok>\d+[A-E]\d+(?:\s*\+\s*\d+[A-E]\d+)*)", work, re.I)
    if m_p:
        rb["wall_top_bars"] = normalize_bar_text_simple(m_p.group("tok"))
        work = work[:m_p.start()] + " " + work[m_p.end():]
    # 未标签的 @ token
    leftover = [m.group(0).strip() for m in BAR_TOKEN_RE.finditer(work)]
    for tok in leftover:
        if not tie_raw and re.search(r"[×xX*]|梅花|矩形|双向", tok):
            tie_raw = tok
        elif not h_raw and not re.search(r"[×xX*]|梅花|矩形|双向", tok):
            h_raw = tok
        elif not v_raw and not re.search(r"[×xX*]|梅花|矩形|双向", tok):
            v_raw = tok
    rb["horizontal"] = normalize_bar_text_simple(h_raw) if h_raw else ""
    rb["vertical"] = normalize_bar_text_simple(v_raw) if v_raw else ""
    if tie_raw:
        ti = parse_tie_spec(tie_raw) or {}
        rb["tie"] = ti.get("raw", tie_raw)
        rb["tie_spec"] = ti
        rb["tie_grade"] = ti.get("grade", "")
        rb["tie_diameter_mm"] = ti.get("diameter_mm")
        rb["tie_spacing_x_mm"] = ti.get("spacing_x_mm")
        rb["tie_spacing_y_mm"] = ti.get("spacing_y_mm")
        rb["tie_layout"] = ti.get("layout", "")
        rb["tie_layout_factor"] = ti.get("layout_factor", 1.0)
    else:
        rb["tie"] = ""
        rb["tie_layout"] = ""
        rb["tie_layout_factor"] = 1.0
    # 分布筋牌号（C10@200 这类没有“根数”前缀，用 BAR_TOKEN_RE 取牌号/直径）
    grades: List[str] = []
    for key in ("horizontal", "vertical"):
        tm = BAR_TOKEN_RE.search(str(rb.get(key) or ""))
        if tm:
            gr = normalize_steel_grade(tm.group("sym"))
            if gr not in grades:
                grades.append(gr)
            if key == "horizontal":
                rb["horizontal_grade"], rb["horizontal_diameter_mm"] = gr, float(tm.group("dia"))
            else:
                rb["vertical_grade"], rb["vertical_diameter_mm"] = gr, float(tm.group("dia"))
    if rb.get("tie_grade") and rb["tie_grade"] not in grades:
        grades.append(rb["tie_grade"])
    rb["bar_grades"] = grades
    return rb


def parse_wall_edge_member_type(name: str) -> str:
    """按 22G101-1 墙柱编号前缀识别边缘构件类型。"""
    n = str(name or "").upper()
    if n.startswith(("YBZ", "YAZ", "YQZ")):
        return "约束边缘构件"
    if n.startswith(("GBZ", "GAZ", "GQZ")):
        return "构造边缘构件"
    if n.startswith("AZ"):
        return "非边缘暗柱"
    if n.startswith("DZ"):
        return "端柱"
    if n.startswith("FBZ"):
        return "扶壁柱"
    return ""


# ---------------------------------------------------------------------------
# 5. 配筋文本摘要 / 柱表-墙表输出辅助
# ---------------------------------------------------------------------------
def rebar_summary_text(rebar: Optional[Dict[str, Any]]) -> str:
    """把 rebar dict 压成一行中文摘要（用于 IFC Pset / Revit / GTJ 核对）。"""
    rb = rebar or {}
    parts: List[str] = []
    if rb.get("main"):
        if rb.get("corner") or rb.get("b_side") or rb.get("h_side"):
            bits = []
            if rb.get("corner"): bits.append(f"角筋{rb['corner']}")
            if rb.get("b_side"): bits.append(f"B边每侧{rb['b_side']}")
            if rb.get("h_side"): bits.append(f"H边每侧{rb['h_side']}")
            parts.append("纵筋(" + "；".join(bits) + f")={rb['main']}")
        else:
            parts.append(f"纵筋={rb['main']}")
    if rb.get("horizontal") or rb.get("vertical"):
        if rb.get("horizontal"): parts.append(f"水平分布筋={rb['horizontal']}")
        if rb.get("vertical"): parts.append(f"竖向分布筋={rb['vertical']}")
    if rb.get("stirrup"):
        extra = rb.get("stirrup_type", "")
        parts.append(f"箍筋={rb['stirrup']}" + (f"（{extra}）" if extra else ""))
    if rb.get("joint_stirrup"):
        parts.append(f"节点区箍筋={rb['joint_stirrup']}")
    if rb.get("tie"):
        lay = rb.get("tie_layout") or (rb.get("tie_spec") or {}).get("layout", "")
        parts.append(f"拉筋={rb['tie']}" + (f"（{lay}）" if lay else ""))
    if rb.get("wall_top_bars"):
        parts.append(f"压墙筋={rb['wall_top_bars']}")
    if rb.get("faces"):
        parts.append(f"分布筋排数={rb['faces']}")
    return "；".join(parts)


def concrete_tables_rows(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把 model.meta.civil_notes 中的混凝土强度等级规则展开为 Excel 行。"""
    rd = (model.get("meta") or {}).get("civil_notes") or {}
    rows: List[Dict[str, Any]] = []
    for r in rd.get("rules") or []:
        if r.get("alias", "").startswith("砌体"):
            continue
        rows.append({
            "楼层范围": r.get("storey_spec") or "全部楼层",
            "构件/构件组": r.get("alias", ""),
            "对应构件类别": "、".join(r.get("categories") or []),
            "混凝土强度等级": r.get("grade", ""),
            "抗渗/抗冻": r.get("durability", ""),
            "混凝土种类": r.get("concrete_type", ""),
            "拌制方式": r.get("mix", ""),
            "识别依据": r.get("source", ""),
        })
    if not rows:
        rows.append({
            "楼层范围": "全部楼层", "构件/构件组": "未注明现浇构件", "对应构件类别": "全部钢筋混凝土构件",
            "混凝土强度等级": rd.get("default_grade", "C30"), "抗渗/抗冻": "",
            "混凝土种类": rd.get("concrete_type", "现浇混凝土"), "拌制方式": rd.get("mix", ""),
            "识别依据": "图纸未给出混凝土强度等级说明，采用默认 C30（需复核）",
        })
    return rows


def reference_rows() -> List[Dict[str, Any]]:
    """土建规则依据表（导出到 GTJ 土建规则工作簿，便于人工复核）。"""
    rows: List[Dict[str, Any]] = []
    for cg in ("C25", "C30", "C35", "C40", "C45", "C50"):
        for sg in ("HPB300", "HRB400", "HRB500"):
            lab = LAB_TABLE[sg].get(cg, 0)
            rows.append({
                "类别": "受拉钢筋基本锚固长度 lab（d≤25）", "混凝土强度等级": cg, "钢筋牌号": sg,
                "系数/数值": f"{lab}d", "依据": "22G101-1 受拉钢筋基本锚固长度表",
                "备注": "d>25 时 HRB400/HRB500 另按 d>25 表增大；抗震 laE=ζaE·lab（一/二级1.15、三级1.05、四级1.00）",
            })
    for label, val in COVER_REFERENCE.items():
        rows.append({"类别": "最小保护层厚度参考", "混凝土强度等级": "-", "钢筋牌号": "-",
                     "系数/数值": f"{val}mm" if isinstance(val, int) else str(val),
                     "依据": "22G101-1 / GB50010-2010(2015年版)", "备注": "以施工图结构设计总说明为准"})
    rows += [
        {"类别": "柱箍筋加密区", "混凝土强度等级": "-", "钢筋牌号": "-", "系数/数值": "max(Hn/6, hc, 500mm)",
         "依据": "22G101-1 柱箍筋加密区构造 / 广联达GTJ柱计算设置", "备注": "嵌固部位柱根加密 Hn/3；梁上起柱/剪力墙上起柱另按图集"},
        {"类别": "梁箍筋加密区", "混凝土强度等级": "-", "钢筋牌号": "-", "系数/数值": "一级 max(2hb,500mm)；二~四级 max(1.5hb,500mm)",
         "依据": "22G101-1 梁箍筋加密区构造", "备注": "本插件默认按 max(1.5hb,500mm) 估算（非抗震/未注明抗震等级）"},
        {"类别": "箍筋弯钩", "混凝土强度等级": "-", "钢筋牌号": "-", "系数/数值": "135°，2×11.9d",
         "依据": "22G101-1 箍筋弯钩构造", "备注": "抗震箍筋末端135°弯钩，平直段≥10d 且≥75mm；本插件按 2×11.9d 估算"},
        {"类别": "复合箍内肢", "混凝土强度等级": "-", "钢筋牌号": "-", "系数/数值": "(b边肢数-2)×内b + (h边肢数-2)×内h",
         "依据": "22G101-1 柱箍筋类型表 / 广联达GTJ柱箍筋肢数输入", "备注": "用于 4×4 等复合箍近似展开，不含弯钩部分截面积精确扣减"},
        {"类别": "剪力墙拉筋", "混凝土强度等级": "-", "钢筋牌号": "-", "系数/数值": "矩形/双向 1/(sx·sy)；梅花 2/(sx·sy)；单根=t-2c+2×11.9d",
         "依据": "22G101-1 墙身表拉筋 / 广联达GTJ剪力墙拉筋布置方式", "备注": "根数按墙净面积估算，梅花为双向网格约2倍；以GTJ节点设置与三维扣减为准"},
        {"类别": "剪力墙水平/竖向分布筋", "混凝土强度等级": "-", "钢筋牌号": "-", "系数/数值": "双面布置：单根长度+2×锚固",
         "依据": "22G101-1 剪力墙墙身配筋构造", "备注": "水平筋伸至端柱/暗柱外侧纵筋内侧弯折，竖向筋锚入基础/楼板；本插件按 2×la 估算"},
        {"类别": "柱拉筋", "混凝土等级": "-", "钢筋牌号": "-", "系数/数值": "沿柱高 @s：根数=floor(H/s)+1；单根=短边内净尺寸+2×11.9d",
         "依据": "22G101-1 柱拉筋构造 / 广联达GTJ柱拉筋输入", "备注": "按短边方向构造估算"},
    ]
    return rows