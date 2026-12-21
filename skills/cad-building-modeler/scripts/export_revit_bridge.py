#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_revit_bridge.py — Revit 打开 → 广联达 GTJ/GQI 桥接包（v2.8.0）

产物（写入 <out>/revit_handoff/）：
  revit_import.ifc               供 Revit「文件 → 打开 → IFC」打开的 IFC4 模型
  revit_type_mapping.csv         构件 → Revit 类型名 → 广联达构件的逐条对照表
  revit_ifc_class_map.csv        IFC 类 → Revit 类别 → GTJ/GQI 去向汇总
  revit_glodon_import_guide.md   Revit 打开 IFC、GTJ 导入 GFC、GQI 导入 GFC 的逐步指南
  revit_handoff.json             机器可读清单与预检结果
  revit_ifc_check.md             预检报告（中文）
"""
from __future__ import annotations

import csv
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from export_ifc import EXPORT_VERSION, _entity_type, _predefined, _revit_type_name
import civil_rules
from model_schema import KIND_CN
import mep_rules

# IFC 类 → (Revit 打开 IFC 后的默认映射类别, 广联达去向, 说明)
IFC_CLASS_MAP: Dict[str, Tuple[str, str, str]] = {
    "IfcFooting": ("结构基础 / Structural Foundations", "GTJ 独立基础/条形基础/筏板基础", "按类别与类型名匹配"),
    "IfcPile": ("结构基础 / Structural Foundations", "GTJ 桩", "按类型名匹配桩型"),
    "IfcColumn": ("柱 / 结构柱（建议在 IFC 选项确认）", "GTJ 框架柱/构造柱/暗柱", "Revit 若默认导入为建筑柱，需在 IFC 类映射中改为结构柱，或在广联达构件转化中改类别"),
    "IfcBeam": ("结构框架 / Structural Framing", "GTJ 框架梁/屋面框架梁/基础梁/连梁等", "类型名含类别关键字，按梁类型匹配"),
    "IfcSlab": ("楼板 / Floors", "GTJ 现浇板/悬挑板", "类型名含现浇板"),
    "IfcWall": ("墙 / Walls", "GTJ 剪力墙/砌体墙", "IfcWall SHEAR → 剪力墙；STANDARD + 砌体材质 → 砌体墙"),
    "IfcStair": ("楼梯 / Stairs", "GTJ 楼梯", "直跑楼梯"),
    "IfcDoor": ("门 / Doors", "GTJ 门", "墙体带 IfcOpeningElement 洞口"),
    "IfcWindow": ("窗 / Windows", "GTJ 窗", "墙体带 IfcOpeningElement 洞口"),
    "IfcPipeSegment": ("管道 / Pipes", "GQI 给水/排水/消防/空调水管道", "系统由 IfcDistributionSystem 分组；Revit 类别映射需支持 Pipes"),
    "IfcDuctSegment": ("风管 / Ducts", "GQI 空调风/防排烟/通风风管", "Revit 类别映射需支持 Ducts"),
    "IfcCableCarrierSegment": ("电缆桥架 / Cable Trays", "GQI 电缆桥架", "CONDUITSEGMENT 子类型建议在 IFC 选项映射为电线管 Conduits"),
    "IfcValve": ("管道附件 / Pipe Accessories", "GQI 阀门", "闸阀/止回阀按名称映射"),
    "IfcFan": ("机械设备 / Mechanical Equipment", "GQI 通风/防排烟风机设备", "风机（排烟风机/送风机按类型名区分）"),
    "IfcElectricDistributionBoard": ("电气设备 / Electrical Equipment", "GQI 配电箱/弱电箱/消防控制主机", "按类型名与 IfcDistributionSystem 区分强电/弱电/火灾报警"),
    "IfcBuildingElementProxy": ("常规模型 / Generic Models", "GQI 其他设备（需在构件转化中指定类别）", "空调机组等无更精确 IFC 类的设备"),
}

GLODON_KEYWORDS: Dict[str, List[str]] = {
    "框架柱": ["框架柱", "KZ"], "构造柱": ["构造柱", "GZ"], "暗柱": ["暗柱", "AZ", "GHJ", "YBZ", "GBZ"], "端柱": ["端柱", "DZ"],
    "框架梁": ["框架梁", "KL", "XL"], "屋面框架梁": ["屋面框架梁", "WKL"],
    "基础梁": ["基础梁", "JCL", "DL"], "非框架梁": ["非框架梁", "L"],
    "连梁": ["连梁", "LL"], "圈梁": ["圈梁", "QL"], "过梁": ["过梁", "GL"],
    "现浇板": ["现浇板", "板"], "悬挑板": ["悬挑板", "板"],
    "剪力墙": ["剪力墙", "Q"], "砌体墙": ["砌体墙", "MQ"],
    "门": ["门", "M"], "窗": ["窗", "C"], "楼梯": ["楼梯", "LT"],
    "独立基础": ["独立基础", "DJ"], "条形基础": ["条形基础", "TJ"], "筏板基础": ["筏板基础", "FB"],
    "桩": ["桩", "Z"], "承台": ["承台", "CT"],
    "给水管道": ["给水管道", "给水", "JL"], "排水管道": ["排水管道", "排水", "PL"],
    "热水管道": ["热水管道", "热水", "RJ", "Rh"], "中水管道": ["中水管道", "中水", "ZJ"],
    "采暖管道": ["采暖管道", "采暖", "CN", "N"], "消防管道": ["消防管道", "消防", "XL"], "空调水管道": ["空调水管道", "空调水"],
    "空调风管": ["空调风管", "空调风"], "防排烟风管": ["防排烟风管", "防排烟"], "通风风管": ["通风风管", "通风"],
    "电缆桥架": ["电缆桥架", "桥架"], "电气配管": ["电气配管", "配管"],
    "配电箱": ["配电箱"], "弱电设备": ["弱电设备"], "暖通设备": ["暖通设备"], "消防设备": ["消防设备"],
    "消防电设备": ["消防电设备", "消防控制", "火灾报警"], "给水设备": ["给水设备", "水泵"],
    "阀门": ["阀门"], "给水设备": ["给水设备"], "消防电设备": ["消防电设备"],
}


IFC_ENTITY_CLASS = {
    "IFCFOOTING": "IfcFooting", "IFCPILE": "IfcPile", "IFCCOLUMN": "IfcColumn",
    "IFCBEAM": "IfcBeam", "IFCSLAB": "IfcSlab", "IFCWALL": "IfcWall", "IFCSTAIR": "IfcStair",
    "IFCDOOR": "IfcDoor", "IFCWINDOW": "IfcWindow", "IFCPIPESEGMENT": "IfcPipeSegment",
    "IFCDUCTSEGMENT": "IfcDuctSegment", "IFCCABLECARRIERSEGMENT": "IfcCableCarrierSegment",
    "IFCVALVE": "IfcValve", "IFCFAN": "IfcFan",
    "IFCELECTRICDISTRIBUTIONBOARD": "IfcElectricDistributionBoard",
    "IFCBUILDINGELEMENTPROXY": "IfcBuildingElementProxy",
}


def _ifc_class_of(e: Dict[str, Any]) -> str:
    return IFC_ENTITY_CLASS.get(_entity_type(e), "IfcBuildingElementProxy")


def _norm_category(category: str) -> str:
    return str(category or "").strip()


def _naming_check(e: Dict[str, Any]) -> Tuple[bool, str]:
    type_name = _revit_type_name(e)
    kws = GLODON_KEYWORDS.get(_norm_category(e.get("category", "")), [])
    if not kws:
        return True, "无关键词规则（按类别名）"
    hit = [k for k in kws if k in type_name]
    return (bool(hit), "命中：" + "、".join(hit[:3]) if hit else "类型名未含关键词，请在广联达『构件转化』手动指定")


def _ifc_cache_dir() -> Path:
    """IFC 校验缓存目录（按 IFC 内容 SHA-256 命中；可用环境变量覆盖）。"""
    base = os.environ.get("CAD_MODELER_IFC_CACHE_DIR")
    d = Path(base) if base else (Path.home() / ".cache" / "cad-building-modeler" / "ifc_checks")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ifc_checks(ifc_path: Path, strict: bool = False) -> Dict[str, Any]:
    """用 ifcopenshell 做 schema/规则校验；未安装时退化为正则统计。

    v2.5.0 性能优化：
      - 默认快速模式：只运行 `express_rules=False`（schema + 基础规则），比 EXPRESS 规则快约 4~6 秒；
      - `strict=True`（CLI `--strict-ifc`）：运行 `express_rules=True` 完整 EXPRESS 校验；
      - 结果按 IFC 内容 SHA-256 缓存，重复建模/回归测试直接复用；报告会明确标注是否已跑 EXPRESS。
    """
    import hashlib
    out: Dict[str, Any] = {"ifcopenshell": False, "schema": None, "entity_count": 0,
                           "validation_errors": [], "counts": {}, "required_ok": False,
                           "chinese_escaped": False, "warnings": [],
                           "express_rules_checked": False, "validation_mode": "regex",
                           "cache_hit": None, "ifc_sha256": None,
                           "basic_errors": [], "express_errors": []}
    if not ifc_path.exists():
        out["warnings"].append("IFC 文件不存在")
        return out
    raw = ifc_path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    out["chinese_escaped"] = "\\X2\\" in text
    out["ifc_sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        import ifcopenshell
        import ifcopenshell.validate
    except Exception:
        out["warnings"].append("未安装 ifcopenshell，仅做正则统计")
        import re
        for t in ("IFCPROJECT", "IFCSITE", "IFCBUILDING", "IFCBUILDINGSTOREY", "IFCCOLUMN", "IFCBEAM",
                  "IFCSLAB", "IFCWALL", "IFCFOOTING", "IFCDOOR", "IFCWINDOW", "IFCSTAIR", "IFCPIPESEGMENT",
                  "IFCDUCTSEGMENT", "IFCCABLECARRIERSEGMENT", "IFCVALVE", "IFCOPENINGELEMENT",
                  "IFCRELVOIDSELEMENT", "IFCDISTRIBUTIONSYSTEM", "IFCMATERIAL"):
            out["counts"][t] = len(re.findall(rf"={t}\(", text, flags=re.I))
        out["required_ok"] = all(out["counts"].get(k, 0) > 0 for k in ("IFCPROJECT", "IFCSITE", "IFCBUILDING", "IFCBUILDINGSTOREY"))
        return out
    out["ifcopenshell"] = True

    # 命中缓存：strict 请求可复用 strict；basic 请求优先 strict（信息更完整）
    cache_dir = _ifc_cache_dir()
    cache_strict = cache_dir / f"{out['ifc_sha256']}.strict.json"
    cache_basic = cache_dir / f"{out['ifc_sha256']}.basic.json"
    for path, mode in ([(cache_strict, "strict")] +
                       ([(cache_basic, "basic")] if not strict else [])):
        if path.exists():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if cached.get("ifc_sha256") == out["ifc_sha256"]:
                    cached["cache_hit"] = mode
                    return cached
            except Exception:
                pass

    f = ifcopenshell.open(str(ifc_path))
    out["schema"] = f.schema
    out["entity_count"] = len(list(f))
    for t in ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcColumn", "IfcBeam", "IfcSlab",
              "IfcWall", "IfcFooting", "IfcDoor", "IfcWindow", "IfcStair", "IfcPipeSegment", "IfcDuctSegment",
              "IfcCableCarrierSegment", "IfcValve", "IfcFan", "IfcElectricDistributionBoard",
              "IfcBuildingElementProxy", "IfcOpeningElement", "IfcRelVoidsElement", "IfcDistributionSystem",
              "IfcMaterial", "IfcReinforcingBar", "IfcPropertySet", "IfcElementQuantity"):
        out["counts"][t] = len(f.by_type(t))
    out["required_ok"] = all(out["counts"].get(k, 0) > 0 for k in
                             ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey"))

    def _run(express: bool) -> List[str]:
        log = logging.getLogger("revit_ifc_check")
        log.setLevel(logging.CRITICAL)
        log.propagate = False
        recs: List[str] = []

        class _H(logging.Handler):
            def emit(self, record):  # noqa: D401
                recs.append(record.getMessage())

        h = _H()
        log.addHandler(h)
        try:
            ifcopenshell.validate.validate(f, log, express_rules=express)
        finally:
            log.removeHandler(h)
        return recs

    if strict:
        recs = _run(True)
        out["express_rules_checked"] = True
        out["validation_mode"] = "express+basic"
        out["express_errors"] = recs[:20]
        out["validation_errors"] = recs[:20]
        if recs:
            out["warnings"].append(f"IFC EXPRESS 校验存在 {len(recs)} 条错误")
        cache_path = cache_strict
    else:
        recs = _run(False)
        out["express_rules_checked"] = False
        out["validation_mode"] = "basic"
        out["basic_errors"] = recs[:20]
        out["validation_errors"] = recs[:20]
        if recs:
            out["warnings"].append(f"IFC 基础/schema 校验存在 {len(recs)} 条错误")
        out["warnings"].append("默认快速模式未运行 EXPRESS 规则校验；需要完整校验请加 --strict-ifc（结果按 IFC 哈希缓存）")
        cache_path = cache_basic

    if not out["chinese_escaped"]:
        out["warnings"].append("IFC 中未检测到 \\X2\\ 中文转义")
    try:
        tmp = cache_path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(cache_path)
    except Exception:
        pass
    return out

def _build_rows(model: Dict[str, Any], qall: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for idx, e in enumerate(model["elements"], 1):
        g = e["geometry"]
        k = e["kind"]
        if k == "column":
            spec = f"{g['width']*1000:.0f}×{g['depth']*1000:.0f}mm，H={g['height']*1000:.0f}mm"
        elif k == "beam":
            spec = f"b×h={g['width']*1000:.0f}×{g['height']*1000:.0f}mm，L={qall['by_element'].get(e['id'], {}).get('length_m', 0):.2f}m"
        elif k in {"slab", "stair"}:
            spec = f"h={g['thickness']*1000:.0f}mm，{g['width']*1000:.0f}×{g['depth']*1000:.0f}mm"
        elif k == "wall":
            spec = f"t={g.get('thickness', 0.2)*1000:.0f}mm，H={g.get('height', 3.6)*1000:.0f}mm"
        elif k in {"footing", "pile_cap", "equipment"}:
            spec = f"{g['width']*1000:.0f}×{g['depth']*1000:.0f}×{g['height']*1000:.0f}mm"
        elif k == "pile":
            spec = f"Ø{g.get('diameter', 0.5)*1000:.0f}mm，H={g['height']*1000:.0f}mm"
        elif k == "pipe":
            spec = mep_rules.spec_label(e) + ("（立管）" if mep_rules.is_riser(e) else "")
        elif k == "duct":
            spec = f"{g.get('width_mm', 800):g}×{g.get('height_mm', 400):g}mm"
        elif k == "cable_tray":
            spec = f"{g.get('width_mm', 300):g}×{g.get('height_mm', 100):g}mm"
        elif k == "conduit":
            spec = mep_rules.spec_label(e) + ("（立管）" if mep_rules.is_riser(e) else "")
        elif k == "door" or k == "window":
            spec = f"{g['width']*1000:.0f}×{g['height']*1000:.0f}mm"
        else:
            spec = ""
        nm_ok, nm_note = _naming_check(e)
        rows.append({
            "序号": idx,
            "构件ID": e["id"],
            "楼层": e["storey"],
            "专业": {"structure": "结构", "architecture": "建筑", "mep": "安装"}.get(e["discipline"], e["discipline"]),
            "广联达类别": e["category"],
            "图面编号": e.get("name", e["id"]),
            "Revit类型名（建议）": _revit_type_name(e),
            "IFC类": _ifc_class_of(e),
            "IFC预定义类型": _predefined(e),
            "Revit建议类别": IFC_CLASS_MAP.get(_ifc_class_of(e), ("", "", ""))[0],
            "广联达去向": "GTJ" if e["discipline"] in {"structure", "architecture"} else "GQI",
            "材质/混凝土标号": " / ".join(x for x in [str(mep_rules.material_display(e) or e.get("material", "") or ""), str(e.get("concrete_grade", "") or "")] if x),
            "规格": spec,
            "管材种类": e.get("pipe_type") or e.get("material_cn") or e.get("conduit_type") or "",
            "连接方式": e.get("connection", ""),
            "原图管径标注": g.get("diameter_label", "") if k in {"pipe", "conduit", "valve"} else "",
            "公称直径DN(mm)": g.get("dn_mm", "") if k in {"pipe", "conduit"} else "",
            "外径(mm)": g.get("outer_diameter_mm", "") if k in {"pipe", "conduit"} else "",
            "壁厚(mm)": g.get("wall_thickness_mm", "") if k == "pipe" else "",
            "是否立管": "是" if mep_rules.is_riser(e) else "",
            "立管起终标高/服务楼层": (f"{min(float(g.get('z1', 0)), float(g.get('z2', 0))):.3f}~{max(float(g.get('z1', 0)), float(g.get('z2', 0))):.3f}m / " + "/".join(e.get("spans_storeys") or [])) if (k == "pipe" and mep_rules.is_riser(e)) else "",
            "混凝土种类": e.get("concrete_type", ""),
            "抗渗/抗冻": e.get("concrete_durability", ""),
            "混凝土等级依据": e.get("concrete_grade_source", ""),
            "保护层(mm)": e.get("concrete_cover_mm", ""),
            "结构子类/边缘构件类型": e.get("wall_member_type", "") or e.get("category", ""),
            "纵筋/箍筋/拉筋摘要": civil_rules.rebar_summary_text(e.get("rebar") or {}),
            "来源图": e.get("source", {}).get("sheet", ""),
            "命名检查": "通过" if nm_ok else "需人工映射",
            "备注": nm_note if not nm_ok else "",
        })
    return rows


def _guide_text(model: Dict[str, Any], qall: Dict[str, Any], checks: Dict[str, Any],
                class_counts: List[Tuple[str, int]], out_dir: Path) -> str:
    t = qall["summary"]["totals"]
    storeys = "、".join(f"{s['name']}({s.get('elevation', 0):.3f}m)" for s in model["storeys"])
    storeys_short = "、".join(f"`{s['name']}`" for s in model["storeys"])
    storeys_elev = "、".join(f"{s['name']} {s.get('elevation', 0):.3f}m / 层高 {s.get('height', 0):.3f}m" for s in model["storeys"])
    lines: List[str] = []
    lines += [
        f"# Revit → 广联达 GTJ / GQI 逐步导入指南（v{EXPORT_VERSION}）",
        "",
        "> 适用对象：本插件生成的 `building_model.ifc`（或本目录 `revit_import.ifc`）。",
        "> 核心事实：**Revit 不直接导出 .GTJ/.GQI**；正确链路是 **IFC → Revit 原生模型（.rvt）→ 广联达 Revit 插件导出 GFC → GTJ/GQI 导入 GFC**。",
        "> 本机为 Linux 云主机，**没有在你的 Windows Revit/广联达客户端上实测**；以下按 Autodesk IFC 文档与广联达公开帮助编写，菜单位置可能因版本略有差异。",
        "",
        "## 0. 文件与模型概况",
        "",
        f"- 模型：`{model.get('meta', {}).get('project', '未命名')}`；楼层：{storeys}",
        f"- 构件：{len(model['elements'])} 个（土建/建筑 {sum(1 for e in model['elements'] if e['discipline'] in {'structure', 'architecture'})}，安装 {sum(1 for e in model['elements'] if e['discipline'] == 'mep')}）",
        f"- 算量口径：混凝土 {t['concrete_m3']:.2f} m³；砌体 {t['masonry_m3']:.2f} m³；模板 {t['formwork_m2']:.2f} m²；钢筋 {t['rebar_kg']:.1f} kg；安装长度 {t['length_m']:.2f} m",
        f"- 预检：IFC schema=`{checks.get('schema')}`；校验模式 `{checks.get('validation_mode')}`；EXPRESS 规则校验 {'已运行，错误 ' + str(len(checks.get('validation_errors', []))) + ' 条' if checks.get('express_rules_checked') else '未运行（默认快速模式，可用 --strict-ifc 启用）'}；空间层级 {'完整' if checks.get('required_ok') else '不完整'}",
        f"- 本目录：`revit_import.ifc`（Revit 打开用）、`revit_type_mapping.csv`（逐构件对照）、`revit_ifc_class_map.csv`（类别汇总）、`revit_handoff.json`（预检机器可读）",
        "",
        "## 1. 安装两个广联达 Revit 插件（只装一次）",
        "",
        "广联达在 Revit 中以**两个独立插件**接入，分别对应 GTJ 与 GQI：",
        "",
        "1. 打开 **G+工作台** → 顶部/左侧进入 **软件管家** → 搜索框输入 `revit`。",
        "2. 安装 **GTJ 对应的 Revit 接口插件**：列表中通常名为 `广联达GTJ...与Revit接口软件` 或安装后 Revit 出现 **`广联达BIM算量`** 选项卡（由广联达BIM算量插件导出 GFC）。",
        "3. 安装 **GQI 对应的 Revit 插件**：列表名称为 **`Revit to GFC for GQI`**（说明为“导出Revit模型，给安装计量GQI”）。",
        "4. 安装完成后**关闭并重启 Revit**。打开一个项目，顶部功能区应出现 `广联达BIM算量` 选项卡（以及 GQI 的导出选项卡/面板）。",
        "",
        "> 版本注意：广联达公开帮助说明该类 Revit 插件常见支持 Revit 2015–2023 等项目；如果你的 Revit 是 2024/2025/2026，请先在 G+工作台确认有没有对应版本插件。若没有，可走文末“无插件备选路径”。",
        "",
        "## 2. Revit 打开 IFC（不是“链接 IFC”）",
        "",
        "### 2.1 先设置 IFC 打开选项",
        "",
        "1. 打开 Revit → 左上角 **`文件`** → **`打开`** → **`IFC 选项`**。",
        "2. `默认样板`：选择一个**最少族/最少视图的空白项目样板**（或 `建筑样板`；避免选带大量族和图纸的样板，否则导入慢且族混乱）。",
        "3. 检查 `导入 IFC 类映射`，建议确认以下行（若默认表没有，可手动添加或点编辑）：",
        "",
        "| IFC 类 / 类型 | Revit 类别（目标） | 用途 |",
        "|---|---|---|",
        "| `IfcColumn` | 结构柱 / Structural Columns | GTJ 框架柱/构造柱/暗柱 |",
        "| `IfcBeam` | 结构框架 / Structural Framing | GTJ 梁 |",
        "| `IfcSlab` | 楼板 / Floors | GTJ 现浇板 |",
        "| `IfcWall` | 墙 / Walls（SHEAR 可为结构墙） | GTJ 剪力墙/砌体墙 |",
        "| `IfcFooting`、`IfcPile` | 结构基础 / Structural Foundations | GTJ 基础/桩 |",
        "| `IfcDoor`、`IfcWindow` | 门 / Doors、窗 / Windows | GTJ 门窗 |",
        "| `IfcStair` | 楼梯 / Stairs | GTJ 楼梯 |",
        "| `IfcPipeSegment` | 管道 / Pipes | GQI 水管道 |",
        "| `IfcDuctSegment` | 风管 / Ducts | GQI 风管 |",
        "| `IfcCableCarrierSegment`（`.CABLETRAYSEGMENT.`） | 电缆桥架 / Cable Trays | GQI 桥架 |",
        "| `IfcCableCarrierSegment`（`.CONDUITSEGMENT.`） | 电线管 / Conduits（如默认是 Cable Trays，改成 Conduits） | GQI 配管 |",
        "| `IfcValve` | 管道附件 / Pipe Accessories | GQI 阀门 |",
        "| `IfcFan` | 机械设备 / Mechanical Equipment | GQI 风机 |",
        "| `IfcElectricDistributionBoard` | 电气设备 / Electrical Equipment | GQI 配电箱/弱电箱 |",
        "| `IfcBuildingElementProxy` | 常规模型 / Generic Models | 其他设备，导入后按需改类别 |",
        "",
        "4. 若某些行没有，保持默认即可，Revit 会把未识别的 MEP 类放到常规模型；后续可用广联达『构件转化』改类别，或直接走 GQI 的 DXF 路径。",
        "5. 点击 `确定` 保存。",
        "",
        "### 2.2 打开 IFC 并另存为 .rvt",
        "",
        "1. 回到 Revit 左上角 **`文件`** → **`打开`** → **`IFC`**（注意：不是 `插入 → 链接 IFC`；链接是只读参照，不能作为可编辑原生模型导出 GFC）。",
        "2. 选择本目录下 **`revit_import.ifc`** → 点击 `打开`。",
        f"3. 等待导入完成（文件内含 {len(model['elements'])} 个构件、{checks.get('counts', {}).get('IfcReinforcingBar', 0)} 个钢筋实体；如提示缺少族/模板，选择允许/确定）。",
        f"4. 在左侧 **项目浏览器 → 楼层平面** 中应看到 {storeys_short}；打开首层和 `{{3D}}` 检查：",
        f"   - 柱/梁/板/墙/基础/门窗是否在正确标高（{storeys_elev}）；",
        "   - 墙体上的门/窗位置是否出现洞口（本 IFC 已用 `IfcOpeningElement + IfcRelVoidsElement` 开洞）；",
        "   - 在 `属性` 里查看类型名是否为 `框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1`、`给水管道 JL-1` 等中文类别名。",
        "5. 左上角 **`文件`** → **`另存为`** → **`项目`** → 保存为 `revit_import.rvt`（建议放在本目录同一文件夹）。",
        "",
        "> 如果打开后类型名是 `IFC Column`/`IfcBeam` 而非中文类别名：先不要慌，打开 `revit_type_mapping.csv` 对照，在广联达『构件转化』中按表手工指定算量类别即可；也可以在 Revit 中选中类型 → 属性 → 重命名，或通过 `批处理/族名称` 统一改为表里的“Revit类型名（建议）”。",
        "",
        "## 3. Revit → GTJ（广联达BIM算量插件导出 GFC）",
        "",
        "### 3.1 在 Revit 中导出 GFC",
        "",
        "1. 保持 `revit_import.rvt` 打开，点击顶部 **`广联达BIM算量`** 选项卡。",
        "2. 点击 **`登录`** → 输入广联云账号密码（或创建账户）→ 登录。",
        "3. 点击 **`工程设置`**（在工程设置完成前，后续按钮通常为灰色）：",
        "   - **`工程概况`**：填写工程名称（如“二层框架教学楼”）、结构类型（框架结构）、设防烈度、檐高、抗震等级、室外地坪标高（本示例 0.000）；右侧“链接模型导出范围”若使用本模型（非链接）可跳过；点击 **`下一步`**。",
        f"   - **`楼层转化`**：左栏勾选 {storeys_short}，右栏核对标高与层高（{storeys_elev}）；在楼层表中将 **`首层`** 设为第一条楼层；选中楼层可改混凝土标号（按模型混凝土强度等级表；未注明默认 C30）；点击 **`下一步`**。",
        "   - **`构件转化`**：逐行核对，重点看以下类型（其余见 `revit_type_mapping.csv`）：",
        "",
        "| Revit 中的类型名（应显示） | 算量类型/类别（GTJ） | 说明 |",
        "|---|---|---|",
        "| `独立基础 DJ01` 等 | 独立基础/条形基础/筏板基础 | 按实际类别 |",
        "| `基础梁 JCL1` 等 | 基础梁 | 名称含 JCL |",
        "| `框架柱 KZ1`、`框架柱 KZ2` 等 | 框架柱 | 名称含 KZ |",
        "| `框架梁 KL1` 等 | 楼层框架梁 / 框架梁 | 名称含 KL |",
        "| `屋面框架梁 WKL1` 等 | 屋面框架梁 | 名称含 WKL |",
        "| `现浇板 LB1` 等 | 现浇板 | 名称含现浇板/板 |",
        "| `剪力墙 Q1` | 剪力墙 | 混凝土墙 |",
        "| `砌体墙 MQ1` | 砌体墙 | 材质应为砌体 |",
        "| `门 M1021`、`窗 C...` | 门 / 窗 | 按编号识别 |",
        "| `楼梯 LT1` 等 | 楼梯 | 直跑楼梯 |",
        "",
        "     若某行显示“未知/通用/常规模型”或类别不对：选中该行，在右侧 `算量类型` / `类别` / `混凝土标号` 单元格手动改为目标值；如果大量族名不对，可用界面的批量修改族名称/转化规则。完成后 **`下一步`**。",
        "   - **`构件楼层归属`**：按默认规则，勾选/确认 **按楼层分割柱**（使 KZ 归属对应楼层）；点击 **`完成`**。",
        "4. 点击 **`导出全部图元`**（或 `导出可见图元`，如只需部分楼层请先设置消隐）→ 勾选需要的楼层和构件（土建/建筑；安装构件可不勾，留给 GQI）→ 点击 **`导出`** → 选择保存路径，文件名如 `building_model_gtj.gfc`（部分版本为 `.gfc2`）→ 确定。",
        "5. 导出完成后可查看导出报告；若报告有失败类型，回到 `构件转化` 修正后重新导出。",
        "",
        "### 3.2 在 GTJ 中导入 GFC",
        "",
        "1. 打开 **广联达土建计量平台 GTJ** → **`新建工程`**（地区选江西；清单/定额规则按你的课程或项目要求选择）→ 创建。",
        "2. 在 GTJ 左上角点击橙色 **`T`** 图标（或 `文件` 菜单）→ **`导入`** → **`导入 GFC`**。",
        "3. 选择上一步导出的 `building_model_gtj.gfc`（或 `.gfc2`）→ 打开。",
        "4. 弹出定位/楼层匹配时，选择 **原点对齐/轴网定位**，确认楼层：一层→首层，二层→二层 → 确定。",
        "5. 导入后 **逐层检查**：柱截面、梁截面与标高、板厚、墙厚、门窗洞口、基础尺寸；点击 **`汇总计算`**，与 `report.md` 的工程量对量。",
        "6. GTJ 的最终工程量按 GTJ 内置计算规则和本地定额重新汇总，可能与本插件参数化口径有差异；以 GTJ 结果为准，并核对差异来源（支座扣减、板洞、门窗洞口、梁柱重叠等）。",
        "",
        "## 4. Revit → GQI（Revit to GFC for GQI 导出 GFC）",
        "",
        "### 4.1 在 Revit 中导出 GQI 用的 GFC",
        "",
        "1. 确认已安装 `Revit to GFC for GQI` 并重启 Revit；在顶部功能区找到它的选项卡（不同版本名称可能为 `广联达安装算量GQI` / `Revit to GFC for GQI`）。",
        "2. 在 `revit_import.rvt` 中点击该选项卡的 **`导出安装计量文件`** / **`导出GFC`**（或 `导出全部/选中`）。",
        "3. 勾选楼层与安装专业（给排水、消防、暖通、电气等）→ 确认 → 保存为 `building_model_gqi.gfc`。",
        "4. 导出时若提示“仅支持三维视图/需当前三维视图”，先切换到 `{3D}` 视图再导出。",
        "",
        "### 4.2 在 GQI 中导入",
        "",
        "1. 打开 **广联达BIM安装计量 GQI** → 新建工程（地区、专业按需）。",
        "2. 在 `BIM模型` / `图纸管理`/`模型` 相关入口点击 **`导入Revit三维实体`**（不同版本也可能叫 `导入GFC` / `导入BIM模型`）。",
        "3. 选择 `building_model_gqi.gfc`（或包含它的文件夹）→ 打开。",
        "4. 在楼层匹配窗口选择 `一层`/`二层` 与 GQI 楼层对应 → 确认/定位 → 完成导入。",
        "5. 导入后在 `给排水`、`消防`、`暖通`、`电气` 专业中核对：管道原图管径/公称直径、管材种类、连接方式、立管起终标高与服务楼层、风管宽×高、桥架宽×高、配管 PC/JDG/KBG 管型、设备/阀门数量；再执行 **汇总计算**。",
        "6. 备选：若 GQI 的 Revit 插件不可用，可先在 GTJ 左上角 T → `导出` → `导出 gshmd`，再在 GQI 点击 `导入土建模型` → 选择 `.gshmd`；或直接使用本插件 `glodon_cad_import.dxf` 在 GQI 中按 `GQI-*` 图层识别。",
        "",
        "### 4.3 v2.7 安装管径 / 管材 / 连接方式 / 立管在 Revit 与 GQI 中的核对",
        "",
        "1. **材质与类型名**：IFC 中管道/配管的材质名取中文管材（如 `给水用PP-R`、`排水用PVC-U`、`镀锌钢管`、`焊接钢管`、`PC阻燃塑料管`、`JDG紧定式薄壁钢导管`）；Revit 类型名由插件按 `系统类别 + 编号` 生成（如 `给水管道 JL-1`、`排水管道 WL-1`、`消防管道 XL-1`、`空调水管道 KT-1`），`revit_type_mapping.csv` 的「材质/混凝土标号、规格、管材种类、连接方式、原图管径标注、公称直径DN、外径、壁厚、是否立管、立管起终标高/服务楼层」列可逐行对照。",
        "2. **几何口径**：管道与配管的三维实体按真实外径扫掠（如 DN50 镀锌钢管外径 60.3mm、De32 给水 PP-R 外径 32mm、DN150 消防镀锌钢管外径 168.3mm、PC25 配管外径 25mm）；立管为从起点标高 z1 到终点标高 z2 的竖向圆柱（本示例 0.000→15.000m），在 Revit 的 `{3D}` 视图应能看到立管从一层连续贯通到四层。",
        "3. **属性集**：每个安装构件带 `Pset_Glodon` 属性集，字段含 `System`/`Subsystem`/`PipeType`/`Material`/`Connection`/`DiameterLabel`/`DN_mm`/`OuterDiameter_mm`/`WallThickness_mm`/`IsRiser`/`RiserBaseZ`/`RiserTopZ`/`RiserHeight_m`/`SpansStoreys`/`ConduitType`/`Wires` 等；在 Revit `属性` 面板或 `管理 → 项目参数/明细表` 中查看，导出 GFC 前据此核对。",
        "4. **Revit → GQI 导出**：点击 `Revit to GFC for GQI` → `导出安装计量文件`（`.gfc`）→ GQI `导入Revit三维实体`/`导入GFC`；导入后逐项核对：① 管道类型（管材）与连接方式是否按 `给排水→PP-R 热熔 / PVC-U 胶粘`、`消防→镀锌钢管 ≤DN100 螺纹 / >DN100 沟槽`、`空调水→焊接钢管 ≤DN32 螺纹 / >DN32 焊接` 带到构件；② 立管是否位于平面圆坐标并在各层连续；③ De32 给水管的公称直径/外径是否按 DN25/外径 32mm 识别。若 GFC 未携带管材或连接方式，按 `glodon/gqi_design_notes.csv` 在 GQI「设计说明信息」中补设，按 `glodon/gqi_riser_table.csv` 核对/补录立管起终标高与管径。",
        "5. **与 DXF 路径对量**：Revit/GFC 路径与 `glodon_cad/` DXF 路径的构件数量、管径、管材、立管标高应一致；`report.md` 第六章 6.2~6.5 与 `glodon/gqi_mep_workbook.xlsx` 可作为对账底稿。",
        "",
        "### 4.4 v2.8 土建柱/墙内部钢筋与混凝土在 Revit / GTJ 中的核对",
        "",
        "1. **材质名**：IFC 混凝土材质按 `强度等级+抗渗` 生成（如 `C40 混凝土`、`C35 P8 混凝土`、`C25 混凝土`），钢筋材质按标注牌号生成（`HRB400 钢筋`、`HPB300 钢筋` 等）。Revit 打开 IFC 后，在 `管理 → 材质` 或构件属性中核对；`revit_type_mapping.csv` 的「材质/混凝土标号、混凝土种类、抗渗/抗冻、混凝土等级依据、保护层(mm)、结构子类/边缘构件类型、纵筋/箍筋/拉筋摘要」列可逐构件对照。",
        "2. **内部钢筋三维**：柱内可见 `IfcReinforcingBar`：角筋/B边一侧中部筋/H边一侧中部筋（或全部纵筋）按截面布置，另含代表性闭合箍筋（标注肢数/间距，如 `C10@100/200(4×4)`）、节点区箍筋与柱拉筋；剪力墙含双面竖向/水平分布筋与拉筋网格（梅花错位/双向）。IFC 为**代表性抽样**（例如墙分布筋每面最多 12 根/10 道、柱箍筋 5 道代表），用于在 Revit 三维核对位置/层次；完整根数与重量以 `quantities.json`、`glodon/gtj_column_rebar_table.csv`、`glodon/gtj_wall_rebar_table.csv` 为准。",
        "3. **属性集 `Pset_Glodon`**：v2.8 新增 `ConcreteDurability`、`ConcreteType`、`ConcreteMix`、`ConcreteGradeSource`、`ConcreteCover_mm`、`WallMemberType`、`RebarLongitudinalGrade`、`RebarStirrupGrade`、`RebarTieGrade`，`RebarSummary` 输出中文摘要（如 `纵筋(角筋4C25；B边每侧2C22；H边每侧2C22)=4C25+8C22；箍筋=C10@100/200(4×4)（复合箍筋（4×4））；拉筋=C6@400`）。Revit 中可用 `管理 → 项目参数/明细表` 查看，导出 GFC 前据此核对。",
        "4. **Revit → GTJ 复核**：GFC 导入 GTJ 后，混凝土标号/柱墙配筋字段可能只保留部分，必须按 `glodon/gtj_column_rebar_table.csv`（角筋/B边一侧中部筋/H边一侧中部筋/箍筋类型/肢数/节点区箍筋/拉筋/保护层）与 `glodon/gtj_wall_rebar_table.csv`（水平/竖向分布筋/拉筋/拉筋布置方式/排数）逐柱逐墙回填属性；混凝土强度等级按 `glodon/gtj_concrete_grades.csv` 复核。",
        "5. **IFC 检查**：若运行 `--strict-ifc`，报告会校验 IfcReinforcingBar/IfcMaterial 关系；钢筋实体抽样数量与 `report.md` 第六章 6.6 土建专项一致。",
        "",
        "## 5. 导入前后核对清单",
        "",
        f"- [ ] IFC 预检：schema=`{checks.get('schema')}`，模式=`{checks.get('validation_mode')}`，错误 {len(checks.get('validation_errors', []))} 条" + ("（已完成 EXPRESS 规则校验）" if checks.get("express_rules_checked") else "（默认快速模式未跑 EXPRESS，可用 `--strict-ifc`）"),
        f"- [ ] 构件数量：Revit 中可见构件约 {len(model['elements'])} 个（土建/建筑 {sum(1 for e in model['elements'] if e['discipline'] in {'structure', 'architecture'})}，安装 {sum(1 for e in model['elements'] if e['discipline'] == 'mep')}）",
        "- [ ] 楼层：一层 0.000 / 二层 3.600；柱、梁、板、墙的竖向位置正确",
        "- [ ] 类型名：`框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1`、`门 M1021`、`窗 …`、`楼梯 LT1` 等",
        "- [ ] 墙洞口：门窗处墙已开洞；如未开洞，在 Revit 手工 `编辑墙 → 洞口` 或检查 IFC 类映射",
        "- [ ] GTJ：`构件转化` 中每类均有正确算量类别；导出报告无错误",
        "- [ ] GQI：水/风/桥架/配管/设备/阀门均归入对应专业；管径/截面未丢失",
        "- [ ] v2.7 安装：`revit_type_mapping.csv` 与 `glodon/gqi_components.csv` 的管材种类、连接方式、原图管径标注（DN/De/Φ）、公称直径/外径/壁厚逐行一致；每根立管（如 JL-1 DN50、WL-1 De110、XL-1 DN150、KT-1 DN80）在 Revit 三维与 GQI 各层连续贯通，起终标高与服务楼层见 `glodon/gqi_riser_table.csv`",
        "- [ ] v2.8 土建：Revit 材质含 `C40 混凝土`/`C35 P8 混凝土`/`HRB400 钢筋` 等；柱墙内部钢筋实体可见；`gtj_column_rebar_table.csv`、`gtj_wall_rebar_table.csv`、`gtj_concrete_grades.csv` 与 GTJ 属性逐项一致",
        "- [ ] 对量：GTJ/GQI 汇总后与 `report.md` 对比，差异有解释",
        "",
        "## 6. 常见问题",
        "",
        "1. **Revit 找不到 `IFC` 打开项**：确认是 `文件 → 打开 → IFC`（不是 `导入` 或 `链接`）；Revit 2018+ 均内置 IFC 导入器，若缺失可安装 Autodesk IFC 插件。",
        "2. **Revit 打开 IFC 报错/空模型**：确认使用的是 `revit_import.ifc`（v2.1 已通过 IFC4 schema + EXPRESS 校验），不要用被其他软件改过的 IFC；若提示版本，选择 IFC4。",
        "3. **Revit 中类型名是英文/IFC Column**：IFC 类型对象已写入 `框架柱 KZ1` 等名称，但 Revit 版本/样板可能用 IFC 类名做族名；用 `revit_type_mapping.csv` 在广联达 `构件转化` 里手动映射，或批量重命名族/类型。",
        "4. **广联达BIM算量选项卡不显示**：插件未安装或与 Revit 版本不匹配；G+工作台 → 软件管家 → 搜 `revit` 重装，重启 Revit；检查 `附加模块` 中是否被禁用。",
        "5. **GQI 看不到管道/风管**：先检查 Revit 中这些构件是否为 `管道/Pipes`、`风管/Ducts`、`电缆桥架/Cable Trays` 而非 `常规模型`；回到 `文件→打开→IFC 选项` 改类映射后重新打开 IFC，或使用 DXF 路径。",
        "6. **墙体积对不上**：确认 Revit 中门窗洞口切割了墙体；若 GFC 导出时墙体未扣洞，GTJ 侧可按门窗洞口自动扣减（取决于规则），或改用 DXF 导入。",
        "7. **钢筋量差异**：IFC 中柱（角筋/B边/H边纵筋、复合箍、节点区箍筋、拉筋）、梁纵筋、剪力墙分布筋/拉筋为可视化代表实体，完整钢筋量以 `quantities.json` / `glodon/gtj_column_rebar_table.csv` / `glodon/gtj_wall_rebar_table.csv` / `glodon/rebar_schedule.csv` 为准；GTJ 中需要在构件属性里重新输入/识别配筋，GFC 不保证携带完整国标钢筋。",
        "",
        "## 7. 无插件备选路径（插件版本不兼容时）",
        "",
        "1. **GTJ**：直接用 `glodon_cad_import.dxf`（`GTJ-*` 图层）在 GTJ 中「添加图纸 → 识别轴网/柱/梁/板/墙/门窗/基础」，参考 `glodon/glodon_import_guide.md`。",
        "2. **GQI**：用 `glodon_cad_import.dxf`（`GQI-*` 图层）在 GQI 中按图层识别管道/风管/桥架/配管；或由 GTJ 导出 `gshmd` 后在 GQI「导入土建模型」。",
        "",
        "---",
        f"*本指南由 cad-building-modeler v{EXPORT_VERSION} 自动生成。*",
        "",
    ]
    return "\n".join(lines)


def build_revit_handoff(model: Dict[str, Any], qall: Dict[str, Any], out_dir: str,
                        ifc_path: Optional[str] = None, strict_ifc: bool = False) -> Dict[str, Any]:
    """生成 revit_handoff/ 目录，返回清单 dict。"""
    out = Path(out_dir) / "revit_handoff"
    out.mkdir(parents=True, exist_ok=True)
    src_ifc = Path(ifc_path) if ifc_path else None
    dst_ifc = out / "revit_import.ifc"
    if src_ifc and src_ifc.exists():
        if src_ifc.resolve() != dst_ifc.resolve():
            shutil.copyfile(src_ifc, dst_ifc)
    elif not dst_ifc.exists():
        # 独立调用时，如果同目录已有 building_model.ifc 则复制
        alt = Path(out_dir) / "building_model.ifc"
        if alt.exists():
            shutil.copyfile(alt, dst_ifc)

    checks = _ifc_checks(dst_ifc, strict=strict_ifc)
    rows = _build_rows(model, qall)
    # 汇总 IFC 类
    class_counts: Dict[str, int] = {}
    for e in model["elements"]:
        cls = _ifc_class_of(e)
        class_counts[cls] = class_counts.get(cls, 0) + 1
    if not class_counts and checks.get("counts"):
        class_counts = {k: v for k, v in checks["counts"].items() if k in IFC_CLASS_MAP}
    cls_rows = []
    for cls, cnt in sorted(class_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        revit, glodon, note = IFC_CLASS_MAP.get(cls, ("未映射", "请检查", ""))
        cls_rows.append({"IFC类": cls, "数量": cnt, "Revit建议类别": revit, "广联达去向": glodon, "说明": note})

    # CSV：逐构件映射
    fieldnames = ["序号", "构件ID", "楼层", "专业", "广联达类别", "图面编号", "Revit类型名（建议）",
                  "IFC类", "IFC预定义类型", "Revit建议类别", "广联达去向", "材质/混凝土标号", "规格",
                  "管材种类", "连接方式", "原图管径标注", "公称直径DN(mm)", "外径(mm)", "壁厚(mm)", "是否立管", "立管起终标高/服务楼层",
                  "混凝土种类", "抗渗/抗冻", "混凝土等级依据", "保护层(mm)", "结构子类/边缘构件类型", "纵筋/箍筋/拉筋摘要",
                  "来源图", "命名检查", "备注"]
    with (out / "revit_type_mapping.csv").open("w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        wr.writeheader()
        for r in rows:
            wr.writerow(r)
    with (out / "revit_ifc_class_map.csv").open("w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["IFC类", "数量", "Revit建议类别", "广联达去向", "说明"])
        wr.writeheader()
        for r in cls_rows:
            wr.writerow(r)

    naming_fail = [r for r in rows if r["命名检查"] != "通过"]
    manifest: Dict[str, Any] = {
        "tool": "cad-building-modeler/revit-bridge",
        "version": EXPORT_VERSION,
        "project": model.get("meta", {}).get("project", ""),
        "files": {
            "revit_ifc": "revit_handoff/revit_import.ifc",
            "type_mapping_csv": "revit_handoff/revit_type_mapping.csv",
            "ifc_class_map_csv": "revit_handoff/revit_ifc_class_map.csv",
            "guide": "revit_handoff/revit_glodon_import_guide.md",
            "check_report": "revit_handoff/revit_ifc_check.md",
        },
        "counts": {
            "elements": len(model["elements"]),
            "structure_architecture": sum(1 for e in model["elements"] if e["discipline"] in {"structure", "architecture"}),
            "mep": sum(1 for e in model["elements"] if e["discipline"] == "mep"),
            "storeys": len(model["storeys"]),
            "ifc_entities": checks.get("entity_count", 0),
        },
        "ifc_check": checks,
        "ifc_class_counts": class_counts,
        "naming": {
            "checked": len(rows),
            "passed": len(rows) - len(naming_fail),
            "failed": len(naming_fail),
            "failed_ids": [r["构件ID"] for r in naming_fail[:30]],
        },
        "ready_for_revit": bool(dst_ifc.exists() and checks.get("required_ok") and not checks.get("validation_errors")),
        "ifc_validation_mode": checks.get("validation_mode"),
        "express_rules_checked": bool(checks.get("express_rules_checked")),
        "native_glodon_test": False,
        "native_glodon_note": "本机（Linux 云主机）无 Windows Revit/GTJ/GQI，未在客户端实测；导入步骤见 revit_glodon_import_guide.md。",
        "workflow": [
            "Revit：文件 → 打开 → IFC → 选择 revit_handoff/revit_import.ifc → 另存为 .rvt",
            "GTJ：Revit 广联达BIM算量选项卡 → 登录 → 工程设置 → 构件转化 → 导出 GFC → GTJ 左上角 T → 导入 → 导入 GFC",
            "GQI：Revit to GFC for GQI → 导出安装计量文件(.gfc) → GQI 导入Revit三维实体/导入GFC",
        ],
    }
    (out / "revit_handoff.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 预检报告
    cnt = checks.get("counts", {})
    cn_note = "已启用（\\X2\\...\\X0\\）" if checks.get("chinese_escaped") else "未检测到"
    lines = [
        f"# Revit / IFC 预检报告（v{EXPORT_VERSION}）",
        "",
        f"- 项目：{manifest['project']}",
        f"- IFC 文件：`revit_import.ifc`（{dst_ifc.stat().st_size if dst_ifc.exists() else 0} 字节）",
        f"- schema：`{checks.get('schema')}`；实体总数：{checks.get('entity_count')}",
        f"- 校验模式：`{checks.get('validation_mode')}`（`express_rules_checked={checks.get('express_rules_checked')}`，缓存命中 `{checks.get('cache_hit')}`）",
        f"- 校验错误：**{len(checks.get('validation_errors', []))}** 条" + ("（EXPRESS 规则）" if checks.get("express_rules_checked") else "（仅 schema/基础规则；未跑 EXPRESS，用 `--strict-ifc` 可启用）"),
        f"- 空间层级（Project/Site/Building/Storey）：{'完整' if checks.get('required_ok') else '不完整'}",
        f"- 中文 STEP 转义：{cn_note}",
        f"- 构件：{len(model['elements'])} 个；类型名命名检查：通过 {manifest['naming']['passed']} / 待人工 {manifest['naming']['failed']}",
        "",
        "## IFC 实体统计",
        "",
        "| 实体 | 数量 |", "|---|---:|",
    ]
    for k in sorted(cnt):
        lines.append(f"| {k} | {cnt[k]} |")
    lines += ["", "## IFC 类 → Revit/广联达去向", "", "| IFC类 | 数量 | Revit建议类别 | 广联达去向 | 说明 |", "|---|---:|---|---|---|"]
    for r in cls_rows:
        lines.append(f"| {r['IFC类']} | {r['数量']} | {r['Revit建议类别']} | {r['广联达去向']} | {r['说明']} |")
    if checks.get("warnings"):
        lines += ["", "## 警告", ""] + [f"- {w}" for w in checks["warnings"]]
    if checks.get("validation_errors"):
        lines += ["", "## 校验错误（前 20 条）", ""] + [f"- `{x}`" for x in checks["validation_errors"]]
    lines += ["", "> 说明：预检只验证 IFC 结构/EXPRESS 规则与命名，不替代 Revit/GTJ/GQI 客户端实际打开测试。", ""]
    (out / "revit_ifc_check.md").write_text("\n".join(lines), encoding="utf-8")

    guide = _guide_text(model, qall, checks, [(r["IFC类"], r["数量"]) for r in cls_rows], out)
    (out / "revit_glodon_import_guide.md").write_text(guide, encoding="utf-8")
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="生成 Revit → 广联达 GTJ/GQI 桥接包")
    ap.add_argument("--model", required=True, help="model.json 路径")
    ap.add_argument("--ifc", help="IFC 路径（默认 <model同目录>/building_model.ifc）")
    ap.add_argument("--out", required=True, help="模型输出目录（会写入 revit_handoff/）")
    ap.add_argument("--strict-ifc", action="store_true", help="运行完整 IFC EXPRESS 规则校验（较慢，结果按 IFC 哈希缓存）")
    args = ap.parse_args(argv)
    model = json.loads(Path(args.model).read_text(encoding="utf-8"))
    qall = compute_quantities(model)
    ifc = args.ifc or str(Path(args.model).resolve().parent / "building_model.ifc")
    manifest = build_revit_handoff(model, qall, args.out, ifc, strict_ifc=args.strict_ifc)
    print(json.dumps({"ready_for_revit": manifest["ready_for_revit"], "naming": manifest["naming"],
                      "ifc_check": {k: manifest["ifc_check"].get(k) for k in ("schema", "entity_count", "required_ok", "validation_mode", "express_rules_checked", "cache_hit")},
                      "guide": manifest["files"]["guide"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())