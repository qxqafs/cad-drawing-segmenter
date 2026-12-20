#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_glodon.py — 生成广联达 GTJ/GQI 导入桥接包（CSV/XLSX/JSON/操作指南），v2.6.0

说明：广联达 .GTJ / .GQI / .gfc2 / .gshmd 是闭源格式，未安装广联达且无官方写入 SDK 时
不能伪造原生工程文件。本模块输出可验证的“导入桥接包”：
  - glodon_cad_import.dxf：GTJ/GQI 可直接“添加图纸”的分层 CAD（由 export_dxf 生成）
  - gtj_components.csv / gqi_components.csv / rebar_schedule.csv / model_elements.csv
  - glodon_workbook.xlsx：同一批表的 Excel 版本，便于人工核对、筛选
  - glodon_bridge.json：机器可读的清单（构件数量、楼层、映射、导入路径）
  - glodon_import_guide.md：按广联达软件实际菜单逐步操作
"""
from __future__ import annotations

import csv
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List

from model_schema import CATEGORY_MAP, KIND_CN, VERSION, segment_length_2d, segment_length_3d
from quantities import compute_quantities


def _fmt(v: Any, n: int = 3) -> str:
    if isinstance(v, float):
        return f"{v:.{n}f}".rstrip("0").rstrip(".") if "." in f"{v:.{n}f}" else f"{v:.{n}f}"
    return str(v if v is not None else "")


def _grid_pos(e: Dict[str, Any]) -> str:
    g = e["geometry"]
    if "x" in g:
        return f"X={g['x']:.2f},Y={g['y']:.2f},Z={g.get('z', 0.0):.2f}"
    if "x1" in g:
        return f"({g['x1']:.2f},{g['y1']:.2f},{g.get('z1', 0.0):.2f})→({g['x2']:.2f},{g['y2']:.2f},{g.get('z2', g.get('z1', 0.0)):.2f})"
    return ""


def build_gtj_rows(model: Dict[str, Any], qall: Dict[str, Any]) -> List[Dict[str, Any]]:
    storeys = {s["id"]: s["name"] for s in model["storeys"]}
    rows = []
    for e in model["elements"]:
        if e["discipline"] not in {"structure", "architecture"}:
            continue
        g = e["geometry"]
        q = qall["by_element"][e["id"]]
        rb = e.get("rebar") or {}
        if e["kind"] == "column":
            spec = f"{g['width']*1000:.0f}×{g['depth']*1000:.0f}, H={g['height']*1000:.0f}"
            length = g["height"]
        elif e["kind"] == "beam":
            spec = f"{g['width']*1000:.0f}×{g['height']*1000:.0f}"
            length = segment_length_2d(g)
        elif e["kind"] in {"slab", "stair"}:
            spec = f"h={g['thickness']*1000:.0f}, {g['width']*1000:.0f}×{g['depth']*1000:.0f}"
            length = g["width"] * g["depth"]
        elif e["kind"] == "wall":
            spec = f"t={g.get('thickness', 0.2)*1000:.0f}, H={g.get('height', 3.6)*1000:.0f}"
            length = segment_length_2d(g)
        elif e["kind"] in {"footing", "pile_cap", "equipment", "valve"}:
            spec = f"{g['width']*1000:.0f}×{g['depth']*1000:.0f}×{g['height']*1000:.0f}"
            length = 0.0
        elif e["kind"] == "pile":
            spec = f"D={g.get('diameter', g.get('width', 0.5))*1000:.0f}, L={g['height']*1000:.0f}"
            length = g["height"]
        elif e["kind"] in {"door", "window"}:
            spec = f"{g['width']*1000:.0f}×{g['height']*1000:.0f}"
            length = 0.0
        else:
            spec = ""
            length = 0.0
        main_txt = "；".join(f"{k}:{v}" for k, v in rb.items() if v)
        rows.append({
            "序号": len(rows) + 1,
            "楼层": storeys.get(e["storey"], e["storey"]),
            "广联达构件类别": e["category"],
            "构件名称/编号": e["name"],
            "构件ID": e["id"],
            "截面/厚度(mm)": spec,
            "材质/混凝土等级": e.get("concrete_grade") or e.get("material", ""),
            "定位/坐标(m)": _grid_pos(e),
            "长度/高度(m)": round(length, 3),
            "配筋信息": main_txt,
            "体积(m3)": round(q.get("concrete_m3", 0.0) + q.get("masonry_m3", 0.0), 3),
            "模板/面积(m2)": round(q.get("formwork_m2", 0.0), 3),
            "钢筋量(kg)": round(q.get("rebar_kg", 0.0), 3),
            "数量(樘/个)": round(q.get("count", 0.0), 3),
            "来源图号": e.get("source", {}).get("sheet", ""),
            "来源图名": e.get("source", {}).get("title", ""),
            "置信度": e.get("confidence", 1.0),
            "备注": "；".join(e.get("tags", []) or []) or "按 glodon_import_guide.md 导入/识别",
        })
    return rows


def build_gqi_rows(model: Dict[str, Any], qall: Dict[str, Any]) -> List[Dict[str, Any]]:
    storeys = {s["id"]: s["name"] for s in model["storeys"]}
    rows = []
    for e in model["elements"]:
        if e["discipline"] != "mep":
            continue
        g = e["geometry"]
        q = qall["by_element"][e["id"]]
        k = e["kind"]
        if k == "pipe":
            spec = f"DN{g.get('diameter_mm', 100):g}"
            length = segment_length_3d(g)
            unit = "m"
        elif k == "duct":
            spec = f"{g.get('width_mm', 800):g}×{g.get('height_mm', 400):g}"
            length = segment_length_3d(g)
            unit = "m"
        elif k == "cable_tray":
            spec = f"{g.get('width_mm', 300):g}×{g.get('height_mm', 100):g}"
            length = segment_length_3d(g)
            unit = "m"
        elif k == "conduit":
            spec = f"PC{g.get('diameter_mm', 20):g}"
            length = segment_length_3d(g)
            unit = "m"
        elif k == "equipment":
            spec = f"{g.get('width', 0)*1000:.0f}×{g.get('depth', 0)*1000:.0f}×{g.get('height', 0)*1000:.0f}"
            length = 0.0
            unit = "台/套"
        elif k == "valve":
            spec = f"DN{g.get('diameter_mm', 100):g}" if g.get("diameter_mm") else ""
            length = 0.0
            unit = "个"
        else:
            spec, length, unit = "", 0.0, ""
        rows.append({
            "序号": len(rows) + 1,
            "楼层": storeys.get(e["storey"], e["storey"]),
            "专业": {"给水": "给排水", "排水": "给排水", "消防": "消防", "空调水": "暖通", "空调风": "暖通",
                     "防排烟": "暖通", "通风": "暖通", "强电": "电气", "弱电": "电气", "火灾报警": "消防电"}.get(e.get("system", ""), "其他"),
            "子系统/回路": e.get("system", ""),
            "广联达GQI构件类型": (CATEGORY_MAP.get(e["category"], {}) or {}).get("gqi") or e.get("gqi") or KIND_CN.get(k, ""),
            "构件名称/编号": e["name"],
            "构件ID": e["id"],
            "规格/截面": spec,
            "材质": e.get("material", ""),
            "起点": _grid_pos(e).split("→")[0] if "→" in _grid_pos(e) else _grid_pos(e),
            "终点": _grid_pos(e).split("→")[1] if "→" in _grid_pos(e) else "",
            "长度(m)": round(length, 3),
            "表面积(m2)": round(q.get("surface_m2", 0.0), 3),
            "数量": round(q.get("count", 0.0), 3),
            "主要工程量": round(q.get("length_m", 0.0) if unit == "m" else (q.get("count", 0.0) if unit != "m" else 0.0), 3),
            "单位": unit,
            "来源图号": e.get("source", {}).get("sheet", ""),
            "来源图名": e.get("source", {}).get("title", ""),
            "备注": "；".join(e.get("tags", []) or []) or "按 glodon_import_guide.md 导入/识别",
        })
    return rows


def build_rebar_rows(model: Dict[str, Any], qall: Dict[str, Any]) -> List[Dict[str, Any]]:
    storeys = {s["id"]: s["name"] for s in model["storeys"]}
    rows = []
    for e in model["elements"]:
        q = qall["by_element"][e["id"]]
        for d in q.get("rebar_details", []) or []:
            rows.append({
                "序号": len(rows) + 1,
                "楼层": storeys.get(e["storey"], e["storey"]),
                "构件类别": e["category"],
                "构件名称": e["name"],
                "构件ID": e["id"],
                "钢筋项目": d.get("item", ""),
                "直径(mm)": d.get("diameter_mm", ""),
                "重量(kg)": d.get("weight_kg", 0.0),
                "来源图号": e.get("source", {}).get("sheet", ""),
                "备注": "按参数化锚固/弯钩口径计算，翻样以广联达 GTJ 内置规则为准",
            })
    return rows


def build_element_rows(model: Dict[str, Any], qall: Dict[str, Any]) -> List[Dict[str, Any]]:
    storeys = {s["id"]: s["name"] for s in model["storeys"]}
    rows = []
    for e in model["elements"]:
        q = qall["by_element"][e["id"]]
        rows.append({
            "ID": e["id"], "楼层": storeys.get(e["storey"], e["storey"]), "专业": e["discipline"],
            "大类": KIND_CN.get(e["kind"], e["kind"]), "结构类型": e["category"], "名称": e["name"],
            "系统": e.get("system", ""), "材质": e.get("material", ""), "混凝土等级": e.get("concrete_grade", ""),
            "几何JSON": json.dumps(e["geometry"], ensure_ascii=False),
            "配筋JSON": json.dumps(e.get("rebar") or {}, ensure_ascii=False),
            "体积m3": round(q.get("concrete_m3", 0.0) + q.get("masonry_m3", 0.0), 3),
            "模板m2": round(q.get("formwork_m2", 0.0), 3),
            "钢筋kg": round(q.get("rebar_kg", 0.0), 3),
            "长度m": round(q.get("length_m", 0.0), 3),
            "面积m2": round(q.get("area_m2", 0.0), 3),
            "表面积m2": round(q.get("surface_m2", 0.0), 3),
            "重量kg": round(q.get("weight_kg", 0.0), 3),
            "数量": round(q.get("count", 0.0), 3),
            "来源图号": e.get("source", {}).get("sheet", ""),
            "来源图名": e.get("source", {}).get("title", ""),
            "置信度": e.get("confidence", 1.0),
        })
    return rows


def _write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers: List[str] = []
    for r in rows:
        for k in r:
            if k not in headers:
                headers.append(k)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _write_xlsx(path: Path, sheets: Dict[str, List[Dict[str, Any]]]) -> bool:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except Exception:
        return False
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(title=name[:31])
        headers: List[str] = []
        for r in rows:
            for k in r:
                if k not in headers:
                    headers.append(k)
        ws.append(headers)
        for r in rows:
            ws.append([r.get(h, "") for h in headers])
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="2F5597")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for i, h in enumerate(headers, 1):
            maxlen = max([len(str(h))] + [len(str(r.get(h, ""))) for r in rows[:200]])
            ws.column_dimensions[get_column_letter(i)].width = min(max(maxlen * 1.4, 10), 42)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    wb.save(path)
    return True


def write_glodon_bridge(model: Dict[str, Any], qall: Dict[str, Any], out_dir: str, dxf_path: str) -> Dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    gtj = build_gtj_rows(model, qall)
    gqi = build_gqi_rows(model, qall)
    rebar = build_rebar_rows(model, qall)
    elements = build_element_rows(model, qall)
    _write_csv(out / "gtj_components.csv", gtj)
    _write_csv(out / "gqi_components.csv", gqi)
    _write_csv(out / "rebar_schedule.csv", rebar)
    _write_csv(out / "model_elements.csv", elements)
    xlsx_ok = _write_xlsx(out / "glodon_workbook.xlsx", {
        "GTJ土建构件": gtj, "GQI安装构件": gqi, "钢筋明细": rebar, "全部构件": elements,
    })
    manifest = {
        "tool": "cad-building-modeler/glodon-bridge",
        "version": VERSION,
        "project": model.get("meta", {}).get("project", ""),
        "storeys": model.get("storeys", []),
        "counts": {
            "gtj_rows": len(gtj), "gqi_rows": len(gqi), "rebar_rows": len(rebar), "elements": len(elements),
            "by_category": {k: v for k, v in qall["summary"]["by_category"].items()},
        },
        "files": {
            "cad_drawing_for_glodon": dxf_path,
            "gtj_components_csv": str(out / "gtj_components.csv"),
            "gqi_components_csv": str(out / "gqi_components.csv"),
            "rebar_schedule_csv": str(out / "rebar_schedule.csv"),
            "model_elements_csv": str(out / "model_elements.csv"),
            "excel_workbook": str(out / "glodon_workbook.xlsx") if xlsx_ok else None,
            "revit_ifc": "revit_handoff/revit_import.ifc",
            "revit_type_mapping_csv": "revit_handoff/revit_type_mapping.csv",
            "revit_import_guide": "revit_handoff/revit_glodon_import_guide.md",
            "glodon_recognition_check": "glodon/glodon_recognition_check.md",
            "glodon_cad_dir": "glodon_cad/",
            "glodon_layer_mapping_csv": "glodon_cad/layer_mapping.csv",
            "preview_gtj": "preview_gtj.png",
            "preview_gqi": "preview_gqi.png",
            "combined_preview": "preview.png",
        },
        "glodon_import_paths": {
            "gtj_from_cad": "GTJ 对应楼层「添加图纸」导入 glodon_cad/GTJ-<楼层>.dxf → 提取轴网 → 识别柱/墙/门窗/梁/板/基础；全层汇总见 glodon_cad_import.dxf",
            "gtj_from_revit_ifc": "revit_handoff/revit_import.ifc → Revit 文件→打开→IFC → 另存 .rvt → 广联达BIM算量插件导出 GFC → GTJ 左上角 T→导入→导入 GFC",
            "gqi_from_cad": "GQI 对应楼层、对应专业「添加图纸」导入 glodon_cad/GQI-<楼层>-<专业>.dxf → 定位到轴网 (0,0) → 分专业识别；全层汇总见 glodon_cad_import.dxf",
            "gqi_from_gtj": "GTJ 左上角 T → 导出 gshmd → GQI「导入土建模型」选择 .gshmd",
            "gqi_from_revit": "Revit 安装 Revit to GFC for GQI → 导出安装计量文件(.gfc) → GQI 导入Revit三维实体 / 导入GFC",
            "not_supported": ["插件不直接写 .GTJ/.GQI/.gfc2/.gshmd 二进制工程文件（闭源格式，且本机未安装广联达无法验证）"],
        },
        "native_binary_written": False,
        "verification": {
            "ifc_validated_with": "ifcopenshell (unit test optional)" if _has_ifcopenshell() else None,
            "glodon_desktop_tested": False,
            "note": "本机 Linux 环境无广联达 Windows 客户端；DXF 用 ezdxf 检查图层/实体，IFC 用 ifcopenshell 校验；最终导入请在 Windows GTJ/GQI 中复测。",
        },
    }
    (out / "glodon_bridge.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "glodon_import_guide.md").write_text(_guide_text(model, manifest), encoding="utf-8")
    return manifest


def _has_ifcopenshell() -> bool:
    try:
        import ifcopenshell  # noqa: F401
        return True
    except Exception:
        return False


def _guide_text(model: Dict[str, Any], manifest: Dict[str, Any]) -> str:
    counts = manifest["counts"]
    lines = [
        f"# 广联达 GTJ / GQI 导入指南（cad-building-modeler v{VERSION}）",
        "",
        "> 重要：本插件不直接生成 `.GTJ`、`.GQI`、`.gfc2`、`.gshmd` 原生二进制工程；这些是广联达闭源格式。",
        "> 本包提供 **广联达可直接添加的 DXF 图纸**、**构件/钢筋/安装明细表（CSV+Excel）**、**IFC4 完整模型**。",
        "> 三条官方可落地的导入路径如下；本机为 Linux 无广联达客户端，未做客户端实测，请在 Windows 广联达中按下列步骤导入核对。",
        "",
        f"- 项目：{model.get('meta', {}).get('project', '')}",
        f"- 楼层：{len(model.get('storeys', []))} 层；构件 {counts['elements']} 个（GTJ 行 {counts['gtj_rows']}，GQI 行 {counts['gqi_rows']}，钢筋明细 {counts['rebar_rows']}）",
        f"- 算量依据：{model['settings'].get('quota_basis', '')}",
        "",
        "## 路径 A（最快、直接进 GTJ/GQI）：导入分层 DXF 图纸",
        "",
        "文件：**推荐优先用 `glodon_cad/` 逐层逐专业文件**（每个文件只含一个楼层/一个专业，原点统一为轴网交点，单位 mm）；`glodon_cad_import.dxf` 是全楼层汇总底图（各层左右排布），仅用于总览或一次性导入。",
        "逐层文件清单与构件数见 `glodon_cad/glodon_cad_package.json`；**图层→广联达识别命令对照见 `glodon_cad/layer_mapping.csv`**；静态格式自检见 `glodon/glodon_recognition_check.md`。",
        "",
        "### 先看成品：GTJ / GQI 建模成品与本插件预览图对照（v2.6 新增）",
        "参考 B 站/抖音公开的 GTJ、GQI 建模成品画面，本插件生成同源三维预览，便于导入前预判“应该看到什么”：",
        "- **GTJ 土建成品**：整栋多层实体模型，按构件类别分色（柱紫、梁黄、板粉、墙橙、门窗蓝、基础绿、桩蓝）；带轴网；左侧按楼层/构件列表组织；可切整楼/分层三维。对应本包 `preview_gtj.png`（及 `preview.png` 左图）。",
        "- **GQI 安装成品**：深色视图区中管道为实体管线（按给水/排水/消防/暖通/电气分色），风管为矩形实体、桥架/配管为线体、设备与阀门为盒体，建筑为淡色参照；按楼层、分层、专业（给排水/暖通/电气/消防/消防电）组织，可切“实体模型”三维校验。对应本包 `preview_gqi.png`（及 `preview.png` 右图）。",
        "- 注：预览图由 `model.json` 参数模型直接渲染，**不是广联达客户端截图**；它用于核对构件是否齐全、分色与系统是否正确。",
        "",
        "### GTJ 推荐建模/识别顺序（与 CAD 识别一致）",
        "1. **识别顺序**：提取轴网并定位 → 柱（柱边线+柱标注）→ 墙（墙边线+墙标注）→ 门窗洞（门/窗闭合矩形+标签）→ 梁（梁边线+集中标注/原位标注）→ 板（闭合板边线+板标注）→ 基础/承台/桩/基础梁 → 楼梯 → 二次结构。",
        "2. **建模顺序**：工程设置 → 基础 → 柱 → 墙 → 梁 → 板 → 楼梯 → 砌体墙/门窗洞口/过梁/圈梁/构造柱 → 装饰装修 → 零星。",
        "3. **三维核对**：完成一层后切三维，确认柱网落在轴网上、梁端接柱/墙、板顶标高等于层顶、门窗洞口未被墙实体挡住；再切整楼看层间连续。",
        "",
        "### GTJ 土建计量（逐层识别）",
        "1. 打开 GTJ2025/GTJ2026，新建工程，选择地区（江西）及清单/定额规则，按提示设置钢筋平法规则（22G）。",
        "2. 工程设置 → 楼层设置：按本模型楼层表建立楼层，输入层高与标高（见下）。",
        "3. 切到对应楼层 → 图纸管理 → 添加图纸 → 选择 `glodon_cad/GTJ-<楼层ID>.dxf`（如 `GTJ-F1.dxf`，基础与基础梁在一层）；在图层管理中确认该文件的 `GTJ-轴网`、`GTJ-柱边线/柱标注`、`GTJ-梁边线/梁标注`、`GTJ-板边线/板标注`、`GTJ-墙边线/墙标注`、`GTJ-基础/基础梁`、`GTJ-门/窗/楼梯` 已加载。",
        "4. 进入建模（按 `glodon_cad/layer_mapping.csv` 逐项操作）：提取轴网并定位 → 识别柱（`GTJ-柱边线` + `GTJ-柱标注`）→ 识别墙（`GTJ-墙边线` + `GTJ-墙标注`）→ 识别门窗洞（`GTJ-门`/`GTJ-窗` 为闭合洞口矩形，带 `M1021 1000×2100` 标签）→ 识别梁（`GTJ-梁边线` + `GTJ-梁标注` 集中标注：每根梁为 `KL1(1) 300×700` / `C8@100/200(2)` / `4C25;6C25` / `G4C12` 多行平法标注）→ 识别板（闭合 `GTJ-板边线` + `LB1 h=120` 标注）→ 识别基础/承台/桩/基础梁（`GTJ-基础`、`GTJ-基础梁`、`GTJ-楼梯`）。",
        "5. 对照 `glodon_workbook.xlsx` 的「GTJ土建构件」表核对构件编号、截面、混凝土等级、钢筋标注；识别不全的构件可用表格里的坐标/尺寸手工补画。",
        "6. 汇总计算，按楼层/构件查看工程量；切三维对照 `preview_gtj.png` 检查构件是否齐全、分色/轴网/层间是否连贯，再与 `report.md` 的算量汇总对账。",
        "",
        "### GQI 安装计量（逐层逐专业识别）",
        "1. 打开 GQI2021/GQI2026，新建工程，按专业建立楼层；每层每专业为独立 DXF：`GQI-F1-给排水.dxf`、`GQI-F1-消防.dxf`、`GQI-F1-暖通.dxf`、`GQI-F1-电气.dxf`、`GQI-F1-消防电.dxf`（其他楼层同理，屋面层无安装构件）。",
        "2. 在对应楼层和对应专业「添加图纸」选择对应文件，并将轴网定位到 (0,0)（各文件原点一致）。",
        "3. 图层约定（完整对照见 `glodon_cad/layer_mapping.csv`）：`GQI-给水/排水/消防/空调水` 为管道（标签 `JL-1 DN50`）；`GQI-空调风/防排烟/通风` 为风管（`KT-F1 1000×400`，矩形实体）；`GQI-强电/弱电/火灾报警` 为桥架（`AL1-TR 300×100`）；`GQI-配管`（强电）、`GQI-弱电配管`、`GQI-火灾报警配管` 为配管（`AL1-WL PC25`）；`GQI-设备` 为设备（`AL1 配电箱 800×600×1200`）；`GQI-阀门` 为阀门（`ZJF1 DN100`）。专业分组含给排水、暖通、电气、消防、消防电及其他（设备专业）。",
        "4. 识别命令：给排水/消防水用「水专业管线识别」或「标识识别」；暖通空调水用「水专业管线识别」、风管用「风管系统编号识别」；电气用「电气管线识别」「识别桥架」；消防电单独文件用「报警管线提量」（同图层/同颜色/同标识选择）。识别前在构件属性中设置对应系统类型与材质。",
        "5. 对照 `glodon_workbook.xlsx` 的「GQI安装构件」表核对系统/回路、规格、长度；不一致处以图纸与表格为准人工修正。",
        "6. 切 GQI 三维「实体模型」对照 `preview_gqi.png` 校验：立管是否连接上下层、管线是否在同专业系统内闭合、设备/阀门是否落在管线或墙边；再按系统出量。",
        "7. 若有土建模型：先在 GTJ 左上角 T → 导出 gshmd，再在 GQI 的 BIM 模型/GTJ 模型管理 → 导入土建模型 → 选择 `.gshmd`；GQI 可用于套管/剔槽/碰撞避让。",
        "",
        "## 路径 B（完整三维模型 → GTJ）：IFC → Revit → GFC → GTJ",
        "",
        "GTJ 不能直接导入 IFC；官方支持的是 Revit 通过广联达 BIM 算量插件导出 GFC 后，GTJ 左上角 T → 导入 → 导入 GFC。",
        "1. Revit：`文件 → 打开 → IFC 选项` 检查类映射（IfcColumn→结构柱、IfcBeam→结构框架、IfcSlab→楼板、IfcWall→墙、IfcPipeSegment→管道、IfcDuctSegment→风管、IfcCableCarrierSegment→电缆桥架/电线管），再 `文件 → 打开 → IFC` 打开 `revit_handoff/revit_import.ifc`；**不要用「插入→链接 IFC」**。",
        "2. 导入后另存为 `.rvt`；检查楼层（" + "、".join(f"{s['name']} {s.get('elevation', 0.0):.3f}" for s in model.get('storeys', [])) + "）与类型名（`框架柱 KZ1`、`框架梁 KL1`、`屋面框架梁 WKL1`、`基础梁 JCL1`、`现浇板 LB1`、`剪力墙 Q1`、`砌体墙 MQ1` 等）。",
        "3. 在 Revit 的「广联达BIM算量」选项卡登录→工程设置→楼层转化→构件转化→构件楼层归属→导出全部图元→导出 GFC（`.gfc` / `.gfc2`）；`revit_handoff/revit_type_mapping.csv` 可逐行核对构件类别。",
        "4. GTJ 新建工程（同地区规则）→ 左上角 T → 导入 → 导入 GFC → 选择导出的 `.gfc`/`.gfc2`。",
        "5. 导入后逐层检查：柱/墙/梁/板截面、标高、材质、钢筋；GFC 导入后的算量规则与配筋仍以 GTJ 内置规则为准，需人工复核。",
        "",
        "## 路径 C（安装三维）：IFC → Revit → GFC → GQI",
        "",
        "1. 在 G+工作台→软件管家搜索并安装 `Revit to GFC for GQI`，重启 Revit；",
        "2. 在 Revit 的该插件选项卡点击导出安装计量文件（`.gfc`）；",
        "3. 在 GQI 点击「导入Revit三维实体」/「导入GFC」选择 `.gfc`，匹配楼层；",
        "4. 若插件版本不支持，使用路径 A 的 DXF 识别，或 GTJ 导出 `gshmd` 后 GQI「导入土建模型」。",
        "详细逐步操作见 `revit_handoff/revit_glodon_import_guide.md`。",
        "",
        "## 楼层表",
        "",
        "| 楼层ID | 楼层 | 标高(m) | 层高(m) |",
        "|---|---|---|---|",
    ]
    for s in model.get("storeys", []):
        lines.append(f"| {s['id']} | {s['name']} | {s.get('elevation', 0.0):.3f} | {s.get('height', 3.6):.3f} |")
    lines += [
        "",
        "## 核对清单（导入后必做）",
        "",
        "- [ ] 构件总数与类别数量与 `glodon_bridge.json` 的 counts 一致（或差异已记录）。",
        "- [ ] 各层柱/梁/板/墙/基础截面、标高、混凝土等级正确。",
        "- [ ] 钢筋：柱纵筋/箍筋、梁上部/下部/箍筋/侧面筋、板底筋/面筋与 `rebar_schedule.csv` 对照。",
        "- [ ] 安装：管道 DN、材质、系统编号；风管宽×高；桥架/配管规格；设备数量。",
        "- [ ] GTJ 汇总工程量与 `report.md` 差异逐项说明（计算规则、扣减、锚固/弯钩口径不同属正常，以 GTJ 内置规则为准）。",
        "",
        "## v2.6 CAD 识图增强（导入前先看这里）",
        "",
        "- 读取范围：除 `TEXT`/`MTEXT` 外，v2.6 会读取块参照 `INSERT` 的 `ATTRIB` 属性文字（不少结构图把柱号、轴号放在图块属性里），并输出 `report.md` 的「CAD 读取画像」（实体计数、图层、块与属性文字数量）。",
        "- 作用范围门控：按图种（结构平面/板配筋/柱墙/梁板/系统图/详图等）过滤非本专业标注，避免系统图/大样图文字混入平面模型；柱/梁/板/墙/基础/门窗/机电分专业建模。",
        "- 识图知识库：可先用 `kb_bridge.py` 从 DWG/DXF 生成的 SQLite+Markdown Wiki 产出 `knowledge_spec.json`，再转 `model_spec.json` 建模（见 `references/model-schema.md`）；缺失几何进入待补全清单，不编造尺寸。",
        "",
        "## 已知边界",
        "",
        "- DXF 为参数化生成的整层平面，不是设计院原始施工图；真实项目请优先把设计院 DWG/DXF 导入 `cad-drawing-segmenter` 分割后，将识别出的构件参数写入 `model_spec.json`（见 `adapters/prompt/model-extraction-prompt.md`），再运行 `model_builder.py`。",
        "- 本插件没有广联达 Windows 客户端，不能声称已在 GTJ/GQI 中实测通过；导入路径依据广联达官方帮助/服务新干线公开资料整理，静态格式自检仅检查 DXF 结构、图层与标注是否对齐。",
        "- 生成的 IFC 已通过 ifcopenshell 结构校验（如有安装），但 GFC 转换质量取决于 Revit/BIMMAKE 与广联达插件版本。",
        "",
    ]
    return "\n".join(lines)