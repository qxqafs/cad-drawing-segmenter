#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_glodon.py — 生成广联达 GTJ/GQI 导入桥接包（CSV/XLSX/JSON/操作指南），v2.7.0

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
import mep_rules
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


def _gqi_professional(system: str) -> str:
    if system == "火灾报警":
        return "消防电"
    if system in {"强电", "弱电"}:
        return "电气"
    if system in {"空调", "空调风", "防排烟", "通风"}:
        return "暖通"
    return mep_rules.gqi_professional_group(system)


def build_gqi_rows(model: Dict[str, Any], qall: Dict[str, Any]) -> List[Dict[str, Any]]:
    storeys = {s["id"]: s["name"] for s in model["storeys"]}
    rows = []
    for e in model["elements"]:
        if e["discipline"] != "mep":
            continue
        g = e["geometry"]
        q = qall["by_element"][e["id"]]
        k = e["kind"]
        riser = bool(mep_rules.is_riser(e))
        z1 = float(g.get("z1", 0.0) or 0.0)
        z2 = float(g.get("z2", z1) or z1)
        spans = e.get("spans_storeys") or (mep_rules.covered_storeys_for((min(z1, z2), max(z1, z2)), model.get("storeys", [])) if riser else [])
        if k == "pipe":
            spec = mep_rules.spec_label(e)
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
            spec = mep_rules.spec_label(e)
            length = segment_length_3d(g)
            unit = "m"
        elif k == "equipment":
            spec = f"{g.get('width', 0)*1000:.0f}×{g.get('depth', 0)*1000:.0f}×{g.get('height', 0)*1000:.0f}"
            length = 0.0
            unit = "台/套"
        elif k == "valve":
            spec = mep_rules.spec_label(e) if (g.get("diameter_mm") or g.get("diameter_label")) else ""
            length = 0.0
            unit = "个"
        else:
            spec, length, unit = "", 0.0, ""
        pos = _grid_pos(e)
        row = {
            "序号": len(rows) + 1,
            "楼层": storeys.get(e["storey"], e["storey"]),
            "专业": _gqi_professional(e.get("system", "")),
            "子系统/回路": e.get("system", ""),
            "输送介质/子系统": " / ".join(x for x in [e.get("system", ""), e.get("subsystem", "")] if x),
            "广联达GQI构件类型": (CATEGORY_MAP.get(e["category"], {}) or {}).get("gqi") or e.get("gqi") or KIND_CN.get(k, ""),
            "构件名称/编号": e["name"],
            "构件ID": e["id"],
            "规格/截面": spec,
            "材质": mep_rules.material_display(e) or e.get("material", ""),
            "管材种类": e.get("pipe_type") or e.get("material_cn") or e.get("conduit_type") or "",
            "连接方式": e.get("connection", ""),
            "原图管径标注": g.get("diameter_label", "") if k in {"pipe", "conduit", "valve"} else "",
            "管径体系": g.get("diameter_system", "") if k in {"pipe", "conduit"} else "",
            "公称直径DN(mm)": g.get("dn_mm", g.get("diameter_mm", "")) if k in {"pipe", "conduit"} else "",
            "外径(mm)": g.get("outer_diameter_mm", "") if k in {"pipe", "conduit"} else "",
            "壁厚(mm)": g.get("wall_thickness_mm", "") if k == "pipe" else "",
            "管道形式": ("立管" if riser else "水平管") if k in {"pipe", "conduit"} else "",
            "是否立管": "是" if riser else "",
            "起点标高(m)": round(min(z1, z2), 3) if k in {"pipe", "conduit", "duct", "cable_tray"} else "",
            "终点标高(m)": round(max(z1, z2), 3) if k in {"pipe", "conduit", "duct", "cable_tray"} else "",
            "立管高度(m)": round(abs(z2 - z1), 3) if riser else "",
            "服务楼层": "/".join(storeys.get(sid, sid) for sid in spans) if riser else (storeys.get(e["storey"], e["storey"]) if k in {"pipe", "conduit", "duct", "cable_tray"} else ""),
            "穿线根数": g.get("wires", "") if k == "conduit" else "",
            "线缆规格": g.get("wire_spec", "") if k == "conduit" else "",
            "起点": pos.split("→")[0] if "→" in pos else pos,
            "终点": pos.split("→")[1] if "→" in pos else "",
            "长度(m)": round(length, 3),
            "表面积(m2)": round(q.get("surface_m2", 0.0), 3),
            "数量": round(q.get("count", 0.0), 3),
            "主要工程量": round(q.get("length_m", 0.0) if unit == "m" else (q.get("count", 0.0) if unit != "m" else 0.0), 3),
            "单位": unit,
            "来源图号": e.get("source", {}).get("sheet", ""),
            "来源图名": e.get("source", {}).get("title", ""),
            "备注": "；".join([x for x in (e.get("tags", []) or []) + ([e.get("riser_note", "")] if riser else []) if x]) or "按 glodon_import_guide.md 导入/识别",
        }
        rows.append(row)
    return rows


def build_mep_rule_rows() -> List[Dict[str, Any]]:
    """管材-连接方式规则参考表（来自 GQI 设计说明默认 / CJJ/T 154-2020 / GB 50015）。"""
    rows: List[Dict[str, Any]] = []
    for i, (key, info) in enumerate(mep_rules.PIPE_TYPES.items(), 1):
        conn = mep_rules.resolve_connection(key, 100.0)[0]
        rows.append({
            "序号": i, "管材类型键": key, "管材/配管种类": info["name"],
            "材质分组": info["group"], "默认连接方式": conn, "规则依据": info["basis"],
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
            "系统": e.get("system", ""), "子系统": e.get("subsystem", ""),
            "管材种类": e.get("pipe_type") or e.get("material_cn") or "", "连接方式": e.get("connection", ""),
            "管径标注": e.get("geometry", {}).get("diameter_label", ""), "是否立管": "是" if e.get("is_riser") else "",
            "材质": mep_rules.material_display(e) or e.get("material", ""), "混凝土等级": e.get("concrete_grade", ""),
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
    # v2.7：安装专业管径/管材/连接方式/立管专项表（GQI 水系统图 & 设计说明可直接照表建构件）
    pipes = [e for e in model.get("elements", []) if e.get("kind") == "pipe"]
    risers = mep_rules.riser_rows(pipes, model.get("storeys", []))
    pipe_sched = mep_rules.pipe_schedule_rows(pipes, qall)
    design_notes = mep_rules.design_note_rows(pipes)
    rule_rows = build_mep_rule_rows()
    _write_csv(out / "gtj_components.csv", gtj)
    _write_csv(out / "gqi_components.csv", gqi)
    _write_csv(out / "gqi_riser_table.csv", risers)
    _write_csv(out / "gqi_pipe_schedule.csv", pipe_sched)
    _write_csv(out / "gqi_design_notes.csv", design_notes)
    _write_csv(out / "gqi_mep_rules.csv", rule_rows)
    _write_csv(out / "rebar_schedule.csv", rebar)
    _write_csv(out / "model_elements.csv", elements)
    xlsx_ok = _write_xlsx(out / "glodon_workbook.xlsx", {
        "GTJ土建构件": gtj, "GQI安装构件": gqi, "钢筋明细": rebar, "全部构件": elements,
    })
    mep_xlsx_ok = _write_xlsx(out / "gqi_mep_workbook.xlsx", {
        "GQI立管表": risers, "GQI管道规格与管材": pipe_sched,
        "GQI设计说明建议": design_notes, "GQI规则依据": rule_rows,
    })
    manifest = {
        "tool": "cad-building-modeler/glodon-bridge",
        "version": VERSION,
        "project": model.get("meta", {}).get("project", ""),
        "storeys": model.get("storeys", []),
        "counts": {
            "gtj_rows": len(gtj), "gqi_rows": len(gqi), "rebar_rows": len(rebar), "elements": len(elements),
            "gqi_pipe_rows": sum(1 for e in model.get("elements", []) if e.get("kind") == "pipe"),
            "gqi_conduit_rows": sum(1 for e in model.get("elements", []) if e.get("kind") == "conduit"),
            "gqi_risers": len(risers),
            "gqi_pipe_schedule_rows": len(pipe_sched),
            "gqi_design_note_rows": len(design_notes),
            "by_category": {k: v for k, v in qall["summary"]["by_category"].items()},
        },
        "files": {
            "cad_drawing_for_glodon": dxf_path,
            "gtj_components_csv": str(out / "gtj_components.csv"),
            "gqi_components_csv": str(out / "gqi_components.csv"),
            "gqi_riser_table_csv": str(out / "gqi_riser_table.csv"),
            "gqi_pipe_schedule_csv": str(out / "gqi_pipe_schedule.csv"),
            "gqi_design_notes_csv": str(out / "gqi_design_notes.csv"),
            "gqi_mep_rules_csv": str(out / "gqi_mep_rules.csv"),
            "gqi_mep_workbook": str(out / "gqi_mep_workbook.xlsx") if mep_xlsx_ok else None,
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
            "gqi_from_cad": "GQI 对应楼层、对应专业「添加图纸」导入 glodon_cad/GQI-<楼层>-<专业>.dxf → 定位到轴网 (0,0) → 先按 gqi_design_notes.csv 设置设计说明（系统-材质-管径-连接方式）→ 水系统图/系统示意图提取立管→平面按系统编号+圆智能布置立管→识别水平管道（保留 DN/De/Φ 标注）→ 风管/桥架/配管/设备/阀门；立管表见 gqi_riser_table.csv，管材连接见 gqi_pipe_schedule.csv",
            "gqi_from_gtj": "GTJ 左上角 T → 导出 gshmd → GQI「导入土建模型」选择 .gshmd",
            "gqi_from_revit": "Revit 安装 Revit to GFC for GQI → 导出安装计量文件(.gfc) → GQI 导入Revit三维实体 / 导入GFC",
            "not_supported": ["插件不直接写 .GTJ/.GQI/.gfc2/.gshmd 二进制工程文件（闭源格式，且本机未安装广联达无法验证）"],
        },
        "mep_summary": {
            "risers": len(risers),
            "pipe_types": qall.get("summary", {}).get("mep_by_pipe_type", {}),
            "connections": qall.get("summary", {}).get("mep_by_connection", {}),
            "gqi_system_schematic_dir": "glodon_cad/gqi_system/",
            "files": ["gqi_riser_table.csv", "gqi_pipe_schedule.csv", "gqi_design_notes.csv", "gqi_mep_rules.csv"],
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
        "### GQI 安装计量（v2.7：逐层逐专业 + 管径 / 管材 / 连接方式 / 立管）",
        "1. 打开 GQI2021/GQI2026，新建工程，按专业建立楼层；每层每专业为独立 DXF：`GQI-F1-给排水.dxf`、`GQI-F1-消防.dxf`、`GQI-F1-暖通.dxf`、`GQI-F1-电气.dxf`、`GQI-F1-消防电.dxf`（其他楼层同理，屋面层无安装构件）。",
        "2. **先设设计说明信息（决定管材与连接方式）**：在 GQI 的工程设置/设计说明信息窗口，对照 `gqi_design_notes.csv`（列：专业、系统、子系统、管材种类、管径条件、连接方式、规则依据）逐行添加默认规则；完整管材目录与默认连接依据见 `gqi_mep_rules.csv`。本包典型规则：给水→给水用PP-R→全部管径→热熔连接；排水→排水用PVC-U→全部管径→胶粘连接；消防（消火栓）→镀锌钢管→DN≤100 螺纹、DN>100 沟槽；空调水/采暖→焊接钢管→DN≤32 螺纹、DN>32 焊接；电气配管→PC 粘接 / JDG 紧定 / KBG 扣压。设置后，识别管道/配管会按“系统-材质-管径”自动生成对应构件。",
        "3. 在对应楼层和对应专业「添加图纸」选择对应文件，并将轴网定位到 (0,0)（各文件原点一致）。",
        "4. **立管（平面图 ↔ 系统图对应）**：① 打开 `glodon_cad/gqi_system/GQI-系统图-给排水.dxf`（消防用 `GQI-系统图-消防.dxf`、暖通空调用 `GQI-系统图-暖通.dxf`），每根立管画为竖线+顶部圆圈+文字 `编号 管径 起标高~终标高 立管`（如 `JL-1 DN50 0.000~15.000 立管`）；② GQI → 水系统图 → 选择系统图 → 点选立管竖线及该标注，核对窗口中的系统编号、管道规格、起点标高、终点标高、系统类型；③ 回到平面图对应楼层，`GQI-<楼层>-<专业>.dxf` 中该立管在它服务的每层都画有半径 120 圆 + 文字 `编号 管径 立管`（如 `JL-1 DN50 立管`+`立管 H=15m`）；用「按系统编号+平面圆智能布置立管」或手动「布置立管」把系统图立管落到平面圆上；④ 若系统图自动提取不完整，直接按 `gqi_riser_table.csv` 的「系统编号 / 管道规格(mm_GQI数值) / 起点标高(m) / 终点标高(m) / 系统类型 / 材质 / 连接方式」在立管属性窗口录入；⑤ 同一系统编号存在多个管径段时用「布置变径立管」按 `gqi_riser_table.csv` 分段录入（本示例 7 根立管均为单一管径：JL-1 DN50、JL-2 De32、WL-1 De110、WL-2 De75、XL-1 DN150、XL-2 DN65、KT-1 DN80，服务 F1~F4）。",
        "5. **水平管道（保留原图管径体系）**：图层约定见 `glodon_cad/layer_mapping.csv`。`GQI-给水` 标签 `JL-1 DN50`、`JL-2 De32`（给水 PP-R：DN50 为公称直径；De32 为公称外径，对应公称 DN25/外径 32mm）；`GQI-排水` 标签 `WL-1 De110`、`WL-2 De75`（PVC-U，De 为公称外径，按排水管径规格 DN110/DN75 建模）；`GQI-消防` 标签 `XL-1 DN150`、`XL-2 DN65`（镀锌钢管）；`GQI-空调水` 标签 `KT-1 DN80`（焊接钢管）；热水/中水并入 `GQI-给水`，采暖并入 `GQI-空调水`。识别时按图层选系统，按标注提取管径；材质和连接方式由第 2 步设计说明自动带出，也可在构件属性中按 `gqi_components.csv` 的「管材种类/连接方式/原图管径标注/公称直径DN(mm)/外径(mm)/壁厚(mm)」逐项核对。",
        "6. 阀门 `GQI-阀门`（如 `ZJF1`，系统/管径/材质继承最近管道，DN 见 `gqi_components.csv`）；风管 `GQI-空调风/防排烟/通风`（`KT-F1 1000×400`）；桥架 `GQI-强电/弱电/火灾报警`（`AL1-TR 300×100`）；配管 `GQI-配管`（强电）、`GQI-弱电配管`、`GQI-火灾报警配管`（标签保留 PC/SC/JDG/KBG/MT/EMT 管型与管径，如 `AL1-WL PC25`；穿线根数/线缆规格见 `gqi_components.csv`）；设备 `GQI-设备`（`AL1 配电箱 800×600×1200`）。专业分组：给排水、暖通、电气、消防、消防电及其他。",
        "7. 识别命令：给排水/消防水用「水专业管线识别」或「标识识别」；暖通空调水用「水专业管线识别」、风管用「风管系统编号识别」；电气用「电气管线识别」「识别桥架」；消防电单独文件用「报警管线提量」。",
        "8. 对照 `glodon_workbook.xlsx` 的「GQI安装构件」表与 `gqi_mep_workbook.xlsx` 的「GQI立管表 / GQI管道规格与管材 / GQI设计说明建议 / GQI规则依据」逐项核对系统/回路、管径、材质、连接方式、立管标高；不一致处以图纸与表格为准人工修正。",
        "9. 切 GQI 三维「实体模型」对照 `preview_gqi.png` 校验：每根立管在 F1~F4 连续贯通（起点 0.000、终点 15.000）、水平管与立管连接、De32 给水外径 32mm、DN150 消防管外径 168.3mm、设备/阀门落在管线或墙边；再按系统出量（管道长度、表面积、保温体积、支架重量以 GQI 内置规则为准）。",
        "10. 若有土建模型：先在 GTJ 左上角 T → 导出 gshmd，再在 GQI 的 BIM 模型/GTJ 模型管理 → 导入土建模型 → 选择 `.gshmd`；GQI 可用于套管/剔槽/碰撞避让。",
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
        "- [ ] 安装：管道原图管径标注（DN/De/dn/Φ×t）、管材种类、连接方式、系统/子系统；风管宽×高；桥架/配管规格；设备数量。",
        "- [ ] 立管：`gqi_riser_table.csv` 每根立管有平面标记（圆+编号）、系统图标记（编号+起终标高）、服务楼层 F1~F4；GQI 水系统图提取结果与表格一致；变径立管分段正确。",
        "- [ ] 管材连接：`gqi_design_notes.csv` 的「系统-管材-管径条件-连接方式」与 GQI 设计说明信息逐行一致（PP-R 热熔、PVC-U 胶粘、镀锌钢管≤DN100 螺纹/>DN100 沟槽、焊接钢管≤DN32 螺纹/>DN32 焊接）。",
        "- [ ] GTJ 汇总工程量与 `report.md` 差异逐项说明（计算规则、扣减、锚固/弯钩口径不同属正常，以 GTJ 内置规则为准）。",
        "",
        "## v2.6 CAD 识图增强（导入前先看这里）",
        "",
        "- 读取范围：除 `TEXT`/`MTEXT` 外，v2.6 会读取块参照 `INSERT` 的 `ATTRIB` 属性文字（不少结构图把柱号、轴号放在图块属性里），并输出 `report.md` 的「CAD 读取画像」（实体计数、图层、块与属性文字数量）。",
        "- 作用范围门控：按图种（结构平面/板配筋/柱墙/梁板/系统图/详图等）过滤非本专业标注，避免系统图/大样图文字混入平面模型；柱/梁/板/墙/基础/门窗/机电分专业建模。",
        "- 识图知识库：可先用 `kb_bridge.py` 从 DWG/DXF 生成的 SQLite+Markdown Wiki 产出 `knowledge_spec.json`，再转 `model_spec.json` 建模（见 `references/model-schema.md`）；缺失几何进入待补全清单，不编造尺寸。",
        "",
        "## v2.7 安装专业专项表（管径 / 管材 / 连接方式 / 立管）",
        "",
        "| 文件 | 内容与用途 |",
        "|---|---|",
        "| `gqi_components.csv` | 全部安装构件明细；v2.7 新增列：输送介质/子系统、管材种类、连接方式、原图管径标注、管径体系、公称直径DN(mm)、外径(mm)、壁厚(mm)、管道形式、是否立管、起点标高(m)、终点标高(m)、立管高度(m)、服务楼层、穿线根数、线缆规格 |",
        "| `gqi_riser_table.csv` | GQI 水系统图立管表：系统类型、系统/子系统、系统编号、立管名称、构件名称、管道规格(mm_GQI数值)、原图管径标注、公称直径DN、外径、壁厚、材质、连接方式、起点/终点标高、立管高度、服务楼层、平面X/Y、平面轴网、平面标记、系统图立管、对应状态、GQI建议布置方式 |",
        "| `gqi_pipe_schedule.csv` | 按「系统-子系统-管材种类-原图管径-连接方式」汇总水平管与立管根数/长度/表面积/重量 |",
        "| `gqi_design_notes.csv` | GQI 设计说明信息规则建议表（专业、系统、子系统、管材种类、管径条件、连接方式、规则依据、包含立管） |",
        "| `gqi_mep_rules.csv` | 支持识别的管材/配管目录（PP-R、PVC-U、HDPE、铸铁、镀锌钢管、焊接钢管、无缝钢管、薄壁不锈钢、铜管、钢塑复合管、PC/SC/JDG/KBG/MT/FPC）及默认连接规则与依据 |",
        "| `gqi_mep_workbook.xlsx` | 上述 4 张安装专项表的 Excel 版本；`glodon_workbook.xlsx` 仍保持原有 4 个工作表不变 |",
        "| `glodon_cad/gqi_system/GQI-系统图-<专业>.dxf` | 给排水/消防/暖通立管系统示意图（竖线+顶部圆圈+`编号 管径 起~终标高 立管` 标注，楼层标高参考线在 GTJ-轴网层），供 GQI「水系统图」选择 |",
        "",
        "**管径口径（与 `mep_rules.py` 单一真源一致）**：",
        "- `DN`：公称直径（如 DN50）；钢管外径按对照表取值（DN50→60.3mm、DN100→114.3mm、DN150→168.3mm），不再把 DN 数值当外径算表面积/重量。",
        "- `De` / `dn`：公称外径（如 De32、dn110）；给水塑料管按对照表反查公称直径（De32→DN25、外径32mm；De110→DN100、外径110mm）；排水 PVC-U 以 De 作为管径规格（De110→DN110、De75→DN75）。",
        "- `Φ108×4` / `D108×4`：外径×壁厚（Φ 保留为管道外径；配筋标注中的 Φ 仍归一为 C，如 4Φ25→4C25、Φ8@200→C8@200）；按外径反查公称直径（Φ108×4→DN100）。",
        "- 电气配管：保留 `PC25`、`JDG20`、`KBG20`、`SC32`、`MT20`、`FPC20` 原管型与管径；默认 3 根线（标注“4根”等按标注）。",
        "",
        "**管材与默认连接（依据 GQI 设计说明默认规则、CJJ/T 154-2020、GB 50015-2019、19S406）**：给水 PP-R 热熔；排水 PVC-U 胶粘；消防镀锌钢管 ≤DN100 螺纹 / >DN100 沟槽；空调水、采暖焊接钢管 ≤DN32 螺纹 / >DN32 焊接；薄壁不锈钢 ≤DN100 卡压 / >DN100 沟槽；标注中显式写出管材或连接方式时优先采用显式值。",
        "",
        "**立管识别口径**：平面图标记（圆 + `编号 管径 [材质] 立管 @轴号`）与系统图立管（`编号 管径 起标高~终标高 立管`、`H=xx 立管` 或轴网式 `JL-1 DN50 A1(0.0)-A1(15.0)`）按系统编号合并为同一根跨层立管；仅平面或仅系统图时降置信度并写入备注，不编造缺失参数。",
        "",        "## 已知边界",
        "",
        "- DXF 为参数化生成的整层平面，不是设计院原始施工图；真实项目请优先把设计院 DWG/DXF 导入 `cad-drawing-segmenter` 分割后，将识别出的构件参数写入 `model_spec.json`（见 `adapters/prompt/model-extraction-prompt.md`），再运行 `model_builder.py`。",
        "- 本插件没有广联达 Windows 客户端，不能声称已在 GTJ/GQI 中实测通过；导入路径依据广联达官方帮助/服务新干线公开资料整理，静态格式自检仅检查 DXF 结构、图层与标注是否对齐。",
        "- 生成的 IFC 已通过 ifcopenshell 结构校验（如有安装），但 GFC 转换质量取决于 Revit/BIMMAKE 与广联达插件版本。",
        "",
    ]
    return "\n".join(lines)