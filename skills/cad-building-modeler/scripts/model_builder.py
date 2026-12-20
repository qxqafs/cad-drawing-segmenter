#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
model_builder.py — 从结构化模型 model.json 生成完整建筑模型、Revit 桥接包与广联达桥接包，v2.6.0

用法：
  python3 model_builder.py --spec model.json --out ./out
  python3 model_builder.py --segment-dir /tmp/cad_out --out ./out   # 先由 cad_extract 从分割图纸提取
  python3 model_builder.py --spec model.json --out ./out --no-preview

输出：
  model.json                 规范化模型
  quantities.json            逐构件工程量（含公式）
  building_model.ifc         IFC4 完整模型（Revit 友好：类型名/材料/洞口/机电系统；含工程量属性）
  revit_handoff/             Revit 打开 IFC → 广联达 GTJ/GQI 桥接包（逐构件映射表 + 逐步指南 + 预检）
  glodon_cad_import.dxf      广联达 GTJ/GQI 分层二维导入图纸
  model_3d.dxf               三维示意 DXF
  glodon/                    广联达桥接包（CSV/XLSX/JSON/导入指南）
  report.md                  中文算量报告
  preview.png                三维轴测预览（可选）
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from export_dxf import export_3d_dxf, export_glodon_dxf, export_glodon_package, export_preview_png  # noqa: E402
from render_views import render_model_views  # noqa: E402
from export_glodon import write_glodon_bridge  # noqa: E402
from glodon_audit import audit_glodon_package  # noqa: E402
from export_revit_bridge import build_revit_handoff  # noqa: E402
from export_ifc import export_ifc  # noqa: E402
from model_schema import CATEGORY_MAP, KIND_CN, VERSION, validate_model  # noqa: E402
from quantities import compute_quantities  # noqa: E402


def _fmt(v: Any, n: int = 2) -> str:
    if isinstance(v, (int, float)):
        return f"{v:.{n}f}"
    return str(v)


def render_report(model: Dict[str, Any], qall: Dict[str, Any], manifest: Dict[str, Any],
                  ifc_ok: bool, preview_ok: bool) -> str:
    s = qall["summary"]
    t = s["totals"]
    storeys = {x["id"]: x for x in model["storeys"]}
    lines: List[str] = []
    lines += [
        f"# 建筑算量模型报告 — {model.get('meta', {}).get('project', '未命名项目')}",
        "",
        f"> 工具：cad-building-modeler v{VERSION}｜生成时间：{model.get('meta', {}).get('generated_at', '')}｜"
        f"算量口径：{qall['meta']['basis']}",
        "",
        "## 一、模型概览",
        "",
        f"- 楼层：{len(model['storeys'])} 层（" + "、".join(f"{x['name']} {x.get('elevation', 0):.3f}m" for x in model["storeys"]) + "）",
        f"- 构件总数：**{len(model['elements'])}** 个",
        f"- 土建/建筑构件：{sum(1 for e in model['elements'] if e['discipline'] in {'structure', 'architecture'})} 个；"
        f"安装构件：{sum(1 for e in model['elements'] if e['discipline'] == 'mep')} 个",
        f"- 混凝土：**{_fmt(t['concrete_m3'])} m³**；砌体：**{_fmt(t['masonry_m3'])} m³**；模板：**{_fmt(t['formwork_m2'])} m²**",
        f"- 钢筋：**{_fmt(t['rebar_kg'])} kg**（{_fmt(t['rebar_kg']/1000.0)} t）；钢构件/管道/风管重量：{_fmt(t['weight_kg'])} kg",
        f"- 安装：管道/风管/桥架/配管长度 {_fmt(t['length_m'])} m；表面积 {_fmt(t['surface_m2'])} m²；设备/阀门 {int(t['count'])} 台/个",
        f"- 生成文件：IFC {'已生成' if ifc_ok else '未生成'}；广联达分层 DXF 已生成；桥接表 {manifest['counts']['elements']} 行；三维预览图 {'已生成' if preview_ok else '未生成'}",
        "- 三维视图：`preview.png`（土建 GTJ 风格 + 安装 GQI 风格双联）、`preview_gtj.png`、`preview_gqi.png`（均为参数模型同源渲染，非广联达客户端截图）。",
    ]
    ex = (model.get("meta") or {}).get("extraction") or {}
    rp = ((ex.get("recognition") or {}).get("reading_profile")) if isinstance(ex, dict) else None
    if isinstance(rp, dict) and rp:
        et = rp.get("entity_totals") or {}
        lines += [
            "",
            "### CAD 读取画像（插件实际从图纸读取到的实体）",
            "",
            f"- 图纸 {rp.get('sheets', 0)} 张；实体类型计数：" + "、".join(f"{k} {v}" for k, v in list(et.items())[:10]) + "。",
            f"- 图层 {len(rp.get('layers') or [])} 个；块参照 INSERT {rp.get('inserts', 0)} 个，块属性文字 {rp.get('insert_attrib_texts', 0)} 条（如有，已纳入柱号/梁号/轴号识别）。",
            "- 说明：块名样本仅用于核对图块是否被读到，不把块名直接当构件；未标注几何的图块不会自动猜测尺寸。",
        ]
    kb = (model.get("meta") or {}).get("knowledge_base")
    if isinstance(kb, dict) and kb:
        lines += [
            "",
            "### 识图知识库桥接（CAD Knowledge Base → model_spec）",
            "",
            f"- 来源：`{kb.get('source_type', '')}` {kb.get('source', '')}；知识库候选 {kb.get('candidate_rows', 0)} 行 → 进入模型 **{kb.get('mapped_elements', len(model['elements']))}** 个构件；待补全 {kb.get('unresolved_rows', 0)} 行。",
            f"- 图纸/来源 {len(kb.get('sheets') or [])} 个；图层 {len(kb.get('layers') or [])} 个；Markdown Wiki {len(kb.get('wiki_files') or [])} 个；类别：{('、'.join(f'{k} {v}' for k, v in sorted((kb.get('categories') or {}).items())) or '见构件统计')}。",
            "- 桥接原则：只转录知识库中显式给出的类别与几何，缺失坐标/端点/截面/直径的记录不编造尺寸；识别数量不等于工程量，楼层标高与层高仍需按施工图楼层表复核。",
        ]
    lines += [
        "",
        "## 二、构件分类统计（区分种类与结构类型）",
        "",
        "| 专业 | 构件类型（结构类型） | 数量 | 混凝土(m³) | 砌体(m³) | 模板(m²) | 钢筋(kg) | 长度(m) | 重量(kg) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_disc_cat: Dict[str, Dict[str, Any]] = {}
    for e in model["elements"]:
        key = (e["discipline"], e["category"])
        by_disc_cat.setdefault(key, {"n": 0, "c": 0.0, "m": 0.0, "f": 0.0, "r": 0.0, "l": 0.0, "w": 0.0})
        q = qall["by_element"][e["id"]]
        d = by_disc_cat[key]
        d["n"] += 1
        d["c"] += q.get("concrete_m3", 0.0)
        d["m"] += q.get("masonry_m3", 0.0)
        d["f"] += q.get("formwork_m2", 0.0)
        d["r"] += q.get("rebar_kg", 0.0)
        d["l"] += q.get("length_m", 0.0)
        d["w"] += q.get("weight_kg", 0.0)
    disc_cn = {"structure": "结构", "architecture": "建筑", "mep": "安装"}
    for (disc, cat), d in sorted(by_disc_cat.items()):
        lines.append(f"| {disc_cn.get(disc, disc)} | {cat} | {d['n']} | {_fmt(d['c'])} | {_fmt(d['m'])} | {_fmt(d['f'])} | {_fmt(d['r'])} | {_fmt(d['l'])} | {_fmt(d['w'])} |")

    lines += [
        "",
        "## 三、工程量汇总（按楼层）",
        "",
        "| 楼层 | 标高(m) | 层高(m) | 混凝土(m³) | 砌体(m³) | 模板(m²) | 钢筋(kg) | 安装长度(m) | 重量(kg) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for st in model["storeys"]:
        q = s["by_storey"].get(st["id"], {})
        lines.append(f"| {st['name']} | {st.get('elevation', 0):.3f} | {st.get('height', 3.6):.3f} | {_fmt(q.get('concrete_m3', 0))} | {_fmt(q.get('masonry_m3', 0))} | "
                     f"{_fmt(q.get('formwork_m2', 0))} | {_fmt(q.get('rebar_kg', 0))} | {_fmt(q.get('length_m', 0))} | {_fmt(q.get('weight_kg', 0))} |")
    lines += [
        "",
        "## 四、主要构件明细（前 80 条，完整见 glodon/workbook 与 quantities.json）",
        "",
        "| ID | 楼层 | 构件类型 | 名称 | 规格/截面 | 体积/砌体(m³) | 模板(m²) | 钢筋(kg) | 长度(m) | 来源图 |",
        "|---|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for e in model["elements"][:80]:
        q = qall["by_element"][e["id"]]
        g = e["geometry"]
        k = e["kind"]
        if k == "column":
            spec = f"{g['width']*1000:.0f}×{g['depth']*1000:.0f}, H={g['height']*1000:.0f}"
        elif k == "beam":
            spec = f"{g['width']*1000:.0f}×{g['height']*1000:.0f}, L={q.get('length_m', 0):.2f}m"
        elif k in {"slab", "stair"}:
            spec = f"h={g['thickness']*1000:.0f}, {g['width']*1000:.0f}×{g['depth']*1000:.0f}"
        elif k == "wall":
            spec = f"t={g.get('thickness', 0.2)*1000:.0f}, H={g.get('height', 3.6)*1000:.0f}"
        elif k == "pipe":
            spec = f"DN{g.get('diameter_mm', 100):g}"
        elif k == "duct":
            spec = f"{g.get('width_mm', 800):g}×{g.get('height_mm', 400):g}"
        elif k == "cable_tray":
            spec = f"{g.get('width_mm', 300):g}×{g.get('height_mm', 100):g}"
        elif k == "conduit":
            spec = f"PC{g.get('diameter_mm', 20):g}"
        elif k in {"footing", "pile_cap", "equipment"}:
            spec = f"{g['width']*1000:.0f}×{g['depth']*1000:.0f}×{g['height']*1000:.0f}"
        elif k == "door" or k == "window":
            spec = f"{g['width']*1000:.0f}×{g['height']*1000:.0f}"
        else:
            spec = ""
        lines.append(f"| {e['id']} | {storeys[e['storey']]['name']} | {e['category']} | {e['name']} | {spec} | {_fmt(q.get('concrete_m3', 0)+q.get('masonry_m3', 0))} | "
                     f"{_fmt(q.get('formwork_m2', 0))} | {_fmt(q.get('rebar_kg', 0))} | {_fmt(q.get('length_m', 0))} | {e.get('source', {}).get('sheet', '')} {e.get('source', {}).get('title', '')} |")
    if len(model["elements"]) > 80:
        lines.append(f"\n> 其余 {len(model['elements'])-80} 个构件见 `quantities.json` / `glodon/model_elements.csv`。")

    lines += ["", "## 五、钢筋明细（按构件汇总）", "",
              "| 构件ID | 构件类型 | 构件名称 | 钢筋项目 | 直径(mm) | 重量(kg) |", "|---|---|---|---|---:|---:|"]
    for row in manifest.get("_rebar_rows", [])[:120]:
        lines.append(f"| {row['构件ID']} | {row['构件类别']} | {row['构件名称']} | {row['钢筋项目']} | {row['直径(mm)']} | {_fmt(row['重量(kg)'])} |")

    lines += ["", "## 六、安装专业汇总", "",
              "| 专业/子系统 | 构件类型 | 数量 | 长度(m) | 表面积(m²) | 重量(kg) | 主要规格 |", "|---|---|---:|---:|---:|---:|---|"]
    mep_agg: Dict[tuple, Dict[str, Any]] = {}
    for e in model["elements"]:
        if e["discipline"] != "mep":
            continue
        key = (e.get("system", "其他"), e["category"])
        d = mep_agg.setdefault(key, {"n": 0, "l": 0.0, "s": 0.0, "w": 0.0, "specs": set()})
        q = qall["by_element"][e["id"]]; g = e["geometry"]
        d["n"] += 1; d["l"] += q.get("length_m", 0.0); d["s"] += q.get("surface_m2", 0.0); d["w"] += q.get("weight_kg", 0.0)
        if e["kind"] == "pipe": d["specs"].add(f"DN{g.get('diameter_mm', 100):g}")
        elif e["kind"] == "duct": d["specs"].add(f"{g.get('width_mm', 800):g}×{g.get('height_mm', 400):g}")
        elif e["kind"] == "cable_tray": d["specs"].add(f"{g.get('width_mm', 300):g}×{g.get('height_mm', 100):g}")
        elif e["kind"] == "conduit": d["specs"].add(f"PC{g.get('diameter_mm', 20):g}")
    for (sysname, cat), d in sorted(mep_agg.items()):
        lines.append(f"| {sysname} | {cat} | {d['n']} | {_fmt(d['l'])} | {_fmt(d['s'])} | {_fmt(d['w'])} | {'、'.join(sorted(d['specs']))} |")

    lines += [
        "",
        "## 七、广联达 GTJ / GQI 导入文件与路径",
        "",
        "| 文件 | 用途 |",
        "|---|---|",
        "| `glodon_cad/GTJ-F1.dxf` … `GTJ-RF.dxf` | **GTJ 推荐**：每个楼层一个独立 DXF，仅含土建/建筑图层，轴网原点 (0,0)，逐层「添加图纸」识别 |",
        "| `glodon_cad/GQI-F1-给排水.dxf` … | **GQI 推荐**：每层按给排水/暖通/电气/消防/消防电拆分为独立 DXF，只含对应专业 GQI-* 图层 |",
        "| `glodon_cad_import.dxf` | 全部楼层汇总底图（每层一张平面左右排布），用于总览或一次性导入 |",
        "| `building_model.ifc` | IFC4 完整三维模型：Revit/BIMMAKE 打开 → 广联达插件导出 GFC(gfc2) → GTJ「导入GFC」 |",
        "| `glodon/glodon_workbook.xlsx` | 4 张 Excel 表：GTJ 构件、GQI 构件、钢筋明细、全部构件（可直接筛选/核对） |",
        "| `glodon/gtj_components.csv` / `gqi_components.csv` | 与 Excel 对应的 CSV（UTF-8-SIG，可直接导入 Excel） |",
        "| `glodon/glodon_import_guide.md` | 按广联达菜单逐项导入、核对清单、边界 |",
        "| `glodon_bridge.json` | 机器可读文件清单/构件计数/路径 |",
        "| `model_3d.dxf` | 三维示意 DXF（按专业分层，非广联达原生格式） |",
        "",
        "- **GTJ**：新建工程（江西规则，22G 平法）→ 楼层设置 → 在对应楼层「添加图纸」导入 `glodon_cad/GTJ-楼层.dxf` → 提取轴网 → 识别柱（边线+标注）/识别梁（边线+提取集中标注）/识别板/识别墙/识别门窗洞/识别基础；或通过 IFC→Revit→GFC→GTJ。",
        "- **GQI**：在对应楼层、对应专业「添加图纸」导入 `glodon_cad/GQI-楼层-专业.dxf` → 定位到轴网 (0,0) → 给排水/消防水用「水专业管线识别/标识识别」，暖通用「风管系统编号识别/水专业管线识别」，电气用「电气管线识别/识别桥架」，消防电用「报警管线提量」；土建模型在 GTJ 左上角 T→导出 gshmd→GQI 导入土建模型。",
        "- **说明**：`.GTJ`、`.GQI`、`.gfc2`、`.gshmd` 为广联达闭源原生格式，本插件不伪造；本机未安装广联达客户端，导入步骤依据官方公开文档整理，需在 Windows GTJ/GQI 中复测。",
        "",
        "## 八、待人工复核项",
        "",
    ]
    review = [e for e in model["elements"] if float(e.get("confidence", 1.0)) < 0.85]
    if review:
        for e in review[:30]:
            lines.append(f"- `{e['id']}` {e['name']}（{e['category']}，置信度 {e.get('confidence')}）：{e.get('source', {}).get('title', '')}")
    else:
        lines.append("- 无低置信度构件（自动识别演示数据）。真实项目请重点复核：截面/标高、配筋、系统图与平面图对应、未注明楼层的通用大样。")
    scope = (model.get("meta", {}).get("extraction", {}).get("recognition", {}) or {}).get("sheet_scope")
    lines += [
        "",
        "## 九、识别质量与误判拦截（图纸范围门控）",
        "",
    ]
    if isinstance(scope, dict) and scope:
        rej_scope = scope.get("rejected_by_scope") or {}
        rej_role = scope.get("rejected_by_role") or {}
        lines += [
            f"- 门控策略：`{scope.get('policy', 'v2.4-sheet-scope')}`；按图种/图名限制可解析构件角色，做到“发现误判→改规则→可重跑”。",
            f"- 图纸范围：跳过非主模型图纸 **{len(scope.get('skipped_sheets', []))}** 张（内装子图/详图/节点/总说明/门窗表等）；限制型系统图 **{len(scope.get('restricted_sheets', []))}** 张（仅保留竖向立管与设备）。",
            f"- 被拦截标注：**{scope.get('rejected_labels', 0)}** 条；按范围：{('、'.join(f'{k} {v}' for k, v in sorted(rej_scope.items())) or '无')}；"
            f"按角色：{('、'.join(f'{k} {v}' for k, v in sorted(rej_role.items())) or '无')}。",
            f"- 文字语法回退：未知/0 图层或墙柱、梁板混层推断 **{scope.get('text_inferred_roles', 0)}** 条（其中混层 {scope.get('ambiguous_layer_texts', 0)} 条）；忽略的非模型图层文字 **{scope.get('ignored_layer_texts', 0)}** 条。",
        ]
        samples = scope.get("rejected_samples") or []
        if samples:
            # 每个 scope 先各取 1 条，再补足到 8 条，保证报告能覆盖内装/楼梯详图/系统图等不同误判来源
            picked, seen_scopes = [], set()
            for x in samples:
                if x.get("scope") not in seen_scopes:
                    picked.append(x); seen_scopes.add(x.get("scope"))
            for x in samples:
                if len(picked) >= 8:
                    break
                if x not in picked:
                    picked.append(x)
            lines += ["", "| 被拦截图纸 | 范围 | 角色 | 标注（截取） |", "|---|---|---|---|"]
            for x in picked[:8]:
                txt = str(x.get("text", "")).replace("|", "/")
                lines.append(f"| {x.get('title', '')} | {x.get('scope', '')} | {x.get('role', '')} | `{txt}` |")
        lines += [
            "",
            "- **识别口径提醒**：以上图元/标注识别数量 ≠ 工程量；工程量以 `quantities.json` 的截面公式及 GTJ/GQI 内置规则复核为准，避免把“识别规模”直接当计量结果。",
        ]
    else:
        lines += [
            "- 本模型由参数化 `model.json` 直接生成（非 CAD 自动提取），未启用图纸范围门控统计；如需误判拦截统计请用 `model_builder.py --segment-dir`。",
        ]
    lines += [
        "",
        "## 十、算量口径与边界",
        "",
        f"- 算量依据参考：{qall['meta']['basis']}；但本报告是**参数化估算口径**，逐条公式见 `quantities.json` 的 `by_element[id].formulas`。",
        "- 混凝土、模板：按构件截面×长度/面积计算；墙体扣减同楼层宿主门窗洞口；未扣梁柱交接等复杂节点。",
        "- 钢筋：纵筋=构件长度+2×35d 锚固；箍筋按加密区/非加密区 + 2×11.9d 弯钩，kg/m=0.00617d²；未做钢筋翻样与下料优化。",
        "- 安装：管道按中心线长度/表面积/钢管理论重量；风管按展开面积（0.75mm 镀锌板估算）；桥架/配管按长度；未计支吊架、防腐保温、预留端头等。",
        "- 广联达最终工程量以 GTJ/GQI 内置清单定额规则、计算设置及人工复核为准。",
        "",
        "## 十一、模型生成流程（参考 AI 算量建模方式）",
        "",
        "1. **图纸分类**：由 `cad-drawing-segmenter` 分割为逐张 DXF，识别专业/楼层/图种（建筑平面、结构柱梁板配筋、基础、安装系统图/平面图）。",
        "2. **构件识别**：按标准标注语法提取编号、截面、配筋、系统/规格、轴网定位并生成 `model.json`；图种/图层门控拦截内装、详图、系统图水平示意等误判，未知/混层按文字语法回退；复杂真实图纸由 AI 使用 `adapters/prompt/model-extraction-prompt.md` 生成同结构 `model.json`。",
        "3. **三维建模**：统一空间坐标、楼层标高、构件分类（框架柱/构造柱、框架梁/连梁/基础梁、现浇板/楼梯、剪力墙/砌体墙、独立基础/承台/桩、给排水/消防/暖通/电气）。",
        "4. **规则校核**：校验楼层/id/宿主洞口/未知类型；输出低置信度与缺配筋清单。",
        "5. **算量与导出**：显式公式算量 → IFC4 + 广联达分层 DXF + GTJ/GQI 明细表 + 导入指南。",
        "",
    ]
    return "\n".join(lines) + "\n"


def _revit_report_section(rm: Dict[str, Any]) -> str:
    chk = rm.get("ifc_check", {})
    lines = [
        "",
        "## 十二、Revit → 广联达 GTJ / GQI 桥接",
        "",
        "- 打开用 IFC：`revit_handoff/revit_import.ifc`（IFC4；" +
        ("EXPRESS 规则预检" if chk.get("express_rules_checked") else "基础 schema 预检（未跑 EXPRESS，--strict-ifc 可启用）") +
        "：" + ("通过" if not chk.get("validation_errors") else f"有 {len(chk.get('validation_errors', []))} 条错误") + "）",
        "- Revit 操作：`文件 → 打开 → IFC → revit_import.ifc` → 另存为 `.rvt`（不要用「链接 IFC」）",
        "- GTJ：Revit `广联达BIM算量` 选项卡 → 工程设置 → 构件转化 → 导出 GFC → GTJ 左上角 T → 导入 → 导入 GFC",
        "- GQI：Revit `Revit to GFC for GQI` → 导出安装计量文件(.gfc) → GQI `导入Revit三维实体` / `导入GFC`",
        "- 逐构件对照表：`revit_handoff/revit_type_mapping.csv`；详细步骤见 `revit_handoff/revit_glodon_import_guide.md`",
        f"- 类型名命名检查：通过 {rm.get('naming', {}).get('passed', 0)} / 待人工映射 {rm.get('naming', {}).get('failed', 0)}",
        "",
    ]
    return "\n".join(lines)


def _glodon_audit_section(ga: Dict[str, Any]) -> str:
    st = ga.get("stats", {})
    lines = [
        "",
        "## 十三、广联达 GTJ / GQI 识别前格式自检",
        "",
        f"- 结果：**{'通过' if ga.get('ok') else '存在 ' + str(len(ga.get('failures', []))) + ' 项问题'}**（静态格式自检，不代表 Windows 客户端实测）。",
        f"- 逐层 GTJ 文件 {st.get('gate_plan_dxf_files', 0)} 个；逐层逐专业 GQI 文件 {st.get('gqi_plan_dxf_files', 0)} 个；GQI 标签核对 {st.get('gqi_elements_checked', 0)} 个、缺失 {st.get('gqi_missing_labels', 0)} 个。",
        f"- 梁集中标注覆盖 {st.get('gate_beam_concentrated_labels', 0)} 根；DXF audit 错误 GTJ {st.get('gate_dxf_audit_errors', 0)} / GQI {st.get('gqi_dxf_audit_errors', 0)}。",
        "- 明细：`glodon/glodon_recognition_check.md`（逐文件图层与构件统计）。",
        "",
    ]
    if ga.get("failures"):
        lines += [f"- 问题：{x}" for x in ga["failures"]]
    return "\n".join(lines) + "\n"


def build_model_from_spec(spec: Dict[str, Any], out_dir: str, *, make_preview: bool = True,
                          ifc: bool = True, dxf: bool = True, strict_ifc: bool = False) -> Dict[str, Any]:
    model = validate_model(spec)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    qall = compute_quantities(model)
    (out / "model.json").write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "quantities.json").write_text(json.dumps(qall, ensure_ascii=False, indent=2), encoding="utf-8")
    ifc_path = out / "building_model.ifc"
    if ifc:
        ifc_path.write_text(export_ifc(model, qall), encoding="utf-8")
    dxf_glodon = out / "glodon_cad_import.dxf"
    dxf_3d = out / "model_3d.dxf"
    glodon_cad_info: List[Dict[str, Any]] = []
    if dxf:
        export_glodon_dxf(model, str(dxf_glodon))
        export_3d_dxf(model, str(dxf_3d))
        glodon_cad_info = export_glodon_package(model, str(out / "glodon_cad"))
    revit_dir = out / "revit_handoff"
    revit_manifest = build_revit_handoff(model, qall, str(out), str(ifc_path) if ifc else None, strict_ifc=strict_ifc)
    glodon_dir = out / "glodon"
    manifest = write_glodon_bridge(model, qall, str(glodon_dir), str(dxf_glodon))
    manifest.setdefault("files", {}).update({
        "glodon_cad_dir": "glodon_cad/",
        "glodon_cad_package_json": "glodon_cad/glodon_cad_package.json",
        "gtj_cad_files": [i["file"] for i in glodon_cad_info if i["software"] == "GTJ"],
        "gqi_cad_files": [i["file"] for i in glodon_cad_info if i["software"] == "GQI"],
        "revit_ifc": "revit_handoff/revit_import.ifc",
        "revit_type_mapping_csv": "revit_handoff/revit_type_mapping.csv",
        "revit_ifc_class_map_csv": "revit_handoff/revit_ifc_class_map.csv",
        "revit_import_guide": "revit_handoff/revit_glodon_import_guide.md",
        "revit_ifc_check": "revit_handoff/revit_ifc_check.md",
        "glodon_recognition_check": "glodon/glodon_recognition_check.md",
        "glodon_recognition_check_json": "glodon/glodon_recognition_check.json",
    })
    manifest["revit_handoff"] = revit_manifest
    manifest["glodon_cad_package"] = glodon_cad_info
    glodon_audit = audit_glodon_package(model, str(out / "glodon_cad"), str(glodon_dir)) if dxf else None
    manifest["glodon_recognition_audit"] = ({
        "ok": glodon_audit["ok"], "client_tested": False, "failures": glodon_audit["failures"],
        "stats": {k: v for k, v in glodon_audit["stats"].items() if k != "layer_counts"},
        "report": "glodon/glodon_recognition_check.md",
    } if glodon_audit else None)
    (glodon_dir / "glodon_bridge.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    preview_ok = False
    preview_files: List[str] = []
    if make_preview:
        vr = render_model_views(model, str(out))
        if vr.get("ok"):
            preview_ok = True
            preview_files = vr.get("files", [])
        else:
            preview_ok = export_preview_png(model, str(out / "preview.png"))
            preview_files = ["preview.png"] if preview_ok else []
        manifest.setdefault("files", {})["previews"] = preview_files
        manifest.setdefault("files", {})["preview_gtj"] = "preview_gtj.png" if "preview_gtj.png" in preview_files else None
        manifest.setdefault("files", {})["preview_gqi"] = "preview_gqi.png" if "preview_gqi.png" in preview_files else None
        (glodon_dir / "glodon_bridge.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    # 供报告使用的钢筋明细
    from export_glodon import build_rebar_rows
    manifest["_rebar_rows"] = build_rebar_rows(model, qall)
    report = render_report(model, qall, manifest, ifc, preview_ok)
    report += _revit_report_section(revit_manifest)
    if glodon_audit:
        report += _glodon_audit_section(glodon_audit)
    (out / "report.md").write_text(report, encoding="utf-8")
    manifest.pop("_rebar_rows", None)
    return {"out_dir": str(out), "model": model, "quantities": qall, "manifest": manifest, "preview": preview_ok,
            "preview_files": preview_files, "revit_manifest": revit_manifest, "glodon_audit": glodon_audit}


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(description="参数化建筑模型生成 + Revit/广联达 GTJ/GQI 桥接包（v2.6.0）")
    ap.add_argument("--spec", help="模型参数 JSON（model.json / model_spec.json）")
    ap.add_argument("--segment-dir", help="cad_segmenter 输出目录（含 result.json 与 segments/*.dxf），自动提取构件后建模")
    ap.add_argument("--out", "-o", default="./building_model_out", help="输出目录")
    ap.add_argument("--no-preview", action="store_true", help="不生成 preview.png")
    ap.add_argument("--no-ifc", action="store_true", help="不生成 IFC")
    ap.add_argument("--no-dxf", action="store_true", help="不生成 DXF")
    ap.add_argument("--strict-ifc", action="store_true", help="运行完整 IFC EXPRESS 校验（默认快速模式；结果按 IFC 哈希缓存）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if not args.spec and not args.segment_dir:
        ap.error("需要 --spec 或 --segment-dir")
    if args.segment_dir:
        from cad_extract import extract_from_segment_dir
        spec = extract_from_segment_dir(args.segment_dir)
        out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
        (out / "extracted_model_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    res = build_model_from_spec(spec, args.out, make_preview=not args.no_preview, ifc=not args.no_ifc, dxf=not args.no_dxf, strict_ifc=args.strict_ifc)
    t = res["quantities"]["summary"]["totals"]
    if not args.quiet:
        print(f"模型已生成：{res['out_dir']}")
        print(f"  构件 {len(res['model']['elements'])} 个；混凝土 {t['concrete_m3']:.2f}m³；模板 {t['formwork_m2']:.2f}m²；钢筋 {t['rebar_kg']:.1f}kg；安装长度 {t['length_m']:.2f}m")
        print("  输出：model.json / quantities.json / building_model.ifc / glodon_cad_import.dxf / glodon_cad/（逐层逐专业）/ model_3d.dxf / glodon/ / revit_handoff/ / report.md / preview.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())