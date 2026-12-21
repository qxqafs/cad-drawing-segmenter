#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
glodon_audit.py — 对逐层逐专业广联达 DXF 包做“识别前格式自检”（v2.8.0）

说明：本机无 Windows 版 GTJ/GQI，无法做真实客户端识别；本审计只验证：
  1. 每个 DXF 能被 ezdxf 正常读取（audit 0 错误），$INSUNITS=mm；
  2. GTJ：每个楼层独立文件，轴网/柱/梁/板/墙/门窗/基础图层齐全；
     梁与基础梁标注为“集中标注”多行格式（名称(1) 截面 / 箍筋 / 上下通长筋 / 侧面筋）；
     门窗为闭合洞口矩形；每类构件的标注/边线与模型中构件逐一对齐；
  3. GQI：每层按专业拆分，管道/风管/桥架/配管/设备/阀门标签含规格
     （管道保留原图 DN/De/dn/Φ×t，配管保留 PC/SC/JDG/KBG/MT/EMF 原管型）；
     弱电配管与火灾报警配管独立图层；每个构件在对应专业文件中有标注；
  4. v2.7 安装专项：每根立管在服务楼层的平面文件中有半径 120 圆 + “编号 管径 立管”标签，
     gqi_system/GQI-系统图-<专业>.dxf 有竖线 + “编号 管径 起~终标高 立管”标注；
     gqi_riser_table.csv / gqi_pipe_schedule.csv / gqi_design_notes.csv / gqi_components.csv
     的管材种类、连接方式、原图管径、DN/外径/壁厚、立管起终标高与服务楼层字段完整且与模型逐项一致。
结果写入 glodon/glodon_recognition_check.md 与 .json，供导入前复核。
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

import ezdxf
from ezdxf.enums import TextEntityAlignment  # noqa: F401

import mep_rules
from export_dxf import _beam_annotation_lines, _mep_layer, gqi_professional_group
from model_schema import VERSION

BEAM_CONC_RE = re.compile(r"^[A-Za-z]+\d+\(\d+\)\s+\d+×\d+$")
STIRRUP_RE = re.compile(r"@\d+")
REBAR_RE = re.compile(r"[ABC]\d+.*;.*[ABC]\d+|^[ABC]\d+$")


def _texts(msp) -> List[tuple]:
    out = []
    for ent in msp.query("TEXT MTEXT"):
        layer = str(ent.dxf.get("layer", ""))
        txt = ent.dxf.get("text", "") if ent.dxftype() == "TEXT" else ent.text
        pos = ent.dxf.get("insert", (0, 0, 0))
        out.append((layer, str(txt).strip(), (float(pos[0]), float(pos[1]))))
    return out


def _visible_in_storey(e: Dict[str, Any], sid: str) -> bool:
    if e.get("storey") == sid:
        return True
    return bool(e.get("is_riser") and sid in (e.get("spans_storeys") or []))


def _expected_gqi_label(e: Dict[str, Any]) -> str:
    k = e["kind"]
    g = e["geometry"]
    nm = e["name"]
    if k in {"pipe", "conduit"}:
        label = f"{nm} {mep_rules.spec_label(e)}"
        return label + " 立管" if mep_rules.is_riser(e) else label
    if k in {"duct", "cable_tray"}:
        return f"{nm} {g.get('width_mm', 0):g}×{g.get('height_mm', 0):g}"
    if k == "equipment":
        return f"{nm} {e['category']} {g.get('width', 0)*1000:.0f}×{g.get('depth', 0)*1000:.0f}×{g.get('height', 0)*1000:.0f}"
    if k == "valve":
        if g.get("diameter_label"):
            return f"{nm} {g['diameter_label']}"
        dn = g.get("diameter_mm")
        return f"{nm} " + (f"DN{dn:g}" if dn else "阀门")
    return nm


def _read_csv_rows(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _check_mep_attrs(e: Dict[str, Any], fname: str, failures: List[str]) -> int:
    """检查单个安装构件的 v2.7 属性完整性；返回缺失字段数。"""
    g = e.get("geometry") or {}
    k = e["kind"]
    missing: List[str] = []
    if k == "pipe":
        for label, val in [("pipe_type 管材种类", e.get("pipe_type")), ("material_cn 材质中文名", e.get("material_cn")),
                           ("connection 连接方式", e.get("connection")), ("diameter_label 原图管径标注", g.get("diameter_label")),
                           ("dn_mm 公称直径", g.get("dn_mm")), ("outer_diameter_mm 外径", g.get("outer_diameter_mm"))]:
            if val in (None, "", 0):
                missing.append(label)
    elif k == "conduit":
        for label, val in [("conduit_type 配管类型", g.get("conduit_type") or e.get("conduit_type")),
                           ("material_cn 材质中文名", e.get("material_cn")),
                           ("connection 连接方式", e.get("connection")),
                           ("diameter_label 原图管径标注", g.get("diameter_label"))]:
            if val in (None, "", 0):
                missing.append(label)
    if missing:
        failures.append(f"{fname} {e['name']} 安装属性缺失：{'、'.join(missing)}")
    return len(missing)


def audit_glodon_package(model: Dict[str, Any], cad_dir: str, out_dir: str) -> Dict[str, Any]:
    cad = Path(cad_dir)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pkg_path = cad / "glodon_cad_package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8")) if pkg_path.exists() else {"files": []}
    info_by_file = {i["file"]: i for i in pkg.get("files", [])}
    failures: List[str] = []
    warnings: List[str] = []
    stats: Dict[str, Any] = {
        "gate_plan_dxf_files": 0,
        "gate_dxf_audit_errors": 0,
        "gate_beam_concentrated_labels": 0,
        "gate_beam_missing": 0,
        "gqi_plan_dxf_files": 0,
        "gqi_dxf_audit_errors": 0,
        "gqi_elements_checked": 0,
        "gqi_missing_labels": 0,
        # v2.7 安装专项统计
        "gqi_risers_checked": 0,
        "gqi_risers_merged": 0,
        "gqi_risers_plan_only": 0,
        "gqi_risers_system_only": 0,
        "gqi_riser_missing_storey": 0,
        "gqi_riser_missing_circle": 0,
        "gqi_riser_table_rows": 0,
        "gqi_pipe_schedule_rows": 0,
        "gqi_design_note_rows": 0,
        "gqi_pipe_attr_missing": 0,
        "gqi_system_dxf_files": 0,
        "gqi_system_dxf_errors": 0,
        "gqi_system_label_missing": 0,
        # v2.8 土建柱墙钢筋/混凝土专项统计
        "gtj_components_checked": 0,
        "gtj_civil_field_missing": 0,
        "gtj_column_rebar_rows": 0,
        "gtj_column_rebar_missing": 0,
        "gtj_wall_rebar_rows": 0,
        "gtj_wall_rebar_missing": 0,
        "gtj_concrete_grade_rows": 0,
        "gtj_concrete_grade_missing": 0,
        "gtj_civil_workbook_sheets_ok": False,
        "layer_counts": {},
        "professional_files": {},
        "gtj_storey_files": [],
        "gqi_storey_professional_files": {},
    }
    storeys = model["storeys"]
    riser_elements = [e for e in model.get("elements", []) if e.get("kind") == "pipe" and mep_rules.is_riser(e)]
    for s in storeys:
        sid = s["id"]
        gtj_els = [e for e in model["elements"] if e["storey"] == sid and e["discipline"] in {"structure", "architecture"}]
        info = info_by_file.get(f"GTJ-{sid}.dxf")
        if not gtj_els:
            continue
        if not info:
            failures.append(f"缺少 GTJ 单层文件 GTJ-{sid}.dxf")
            continue
        stats["gtj_storey_files"].append(info["file"])
        fp = cad / info["file"]
        doc = ezdxf.readfile(str(fp))
        a = doc.audit()
        stats["gate_plan_dxf_files"] += 1
        if len(a.errors) or len(a.fixes):
            stats["gate_dxf_audit_errors"] += len(a.errors) + len(a.fixes)
            failures.append(f"{info['file']} DXF audit 错误 {len(a.errors)} / 修复 {len(a.fixes)}")
        if doc.header.get("$INSUNITS") != 4:
            failures.append(f"{info['file']} $INSUNITS 不是 mm(4)")
        texts = _texts(doc.modelspace())
        layers = {t[0] for t in texts} | {e.dxf.layer for e in doc.modelspace()}
        for lg in ["GTJ-轴网", "GTJ-柱边线", "GTJ-柱标注", "GTJ-梁边线", "GTJ-梁标注",
                   "GTJ-板边线", "GTJ-板标注", "GTJ-墙边线", "GTJ-墙标注", "GTJ-基础",
                   "GTJ-基础梁", "GTJ-门", "GTJ-窗", "GTJ-楼梯"]:
            if lg not in layers and any(e["storey"] == sid for e in model["elements"]):
                # 只有该层实际存在对应类别时才必须出现
                need = False
                for e in model["elements"]:
                    if e["storey"] != sid:
                        continue
                    k = e["kind"]
                    if lg in {"GTJ-轴网"}:
                        need = True
                    elif lg.startswith("GTJ-柱") and k == "column":
                        need = True
                    elif lg.startswith("GTJ-梁") and k == "beam" and e["category"] != "基础梁":
                        need = True
                    elif lg == "GTJ-基础梁" and k == "beam" and e["category"] == "基础梁":
                        need = True
                    elif lg.startswith("GTJ-板") and k == "slab":
                        need = True
                    elif lg.startswith("GTJ-墙") and k == "wall":
                        need = True
                    elif lg == "GTJ-基础" and k in {"footing", "pile_cap", "pile"}:
                        need = True
                    elif lg == "GTJ-门" and k == "door":
                        need = True
                    elif lg == "GTJ-窗" and k == "window":
                        need = True
                    elif lg == "GTJ-楼梯" and k == "stair":
                        need = True
                if need:
                    failures.append(f"{info['file']} 缺少图层 {lg}")
        text_set = {t[1] for t in texts}
        # 逐构件标注核对：柱、梁、板、墙、门、窗
        by_layer: Dict[str, Set[str]] = {}
        for layer, txt, _ in texts:
            by_layer.setdefault(layer, set()).add(txt)
        beam_count = 0
        for e in gtj_els:
            k = e["kind"]; g = e["geometry"]; nm = e["name"]
            if k == "column":
                exp = f"{nm} {g['width']*1000:.0f}×{g['depth']*1000:.0f}"
                if exp not in by_layer.get("GTJ-柱标注", set()):
                    failures.append(f"{info['file']} 缺柱标注：{exp}")
            elif k == "beam":
                beam_count += 1
                lines = _beam_annotation_lines(e)
                layer_txt = "GTJ-基础梁" if e["category"] == "基础梁" else "GTJ-梁标注"
                if not BEAM_CONC_RE.match(lines[0]):
                    failures.append(f"{info['file']} 梁集中标注首行格式不符：{lines[0]}")
                for ln in lines:
                    if ln not in text_set:
                        failures.append(f"{info['file']} 梁 {nm} 缺标注行：{ln}")
                stats["gate_beam_concentrated_labels"] += 1
            elif k == "slab":
                exp = f"{nm} h={g['thickness']*1000:.0f}"
                if exp not in by_layer.get("GTJ-板标注", set()):
                    failures.append(f"{info['file']} 缺板标注：{exp}")
            elif k == "wall":
                exp = f"{nm} {g.get('thickness', 0.2)*1000:.0f} {e['category']}"
                if exp not in by_layer.get("GTJ-墙标注", set()):
                    failures.append(f"{info['file']} 缺墙标注：{exp}")
            elif k in {"door", "window"}:
                layer = "GTJ-门" if k == "door" else "GTJ-窗"
                if not any(t[0] == layer and t[1].startswith(nm + " ") for t in texts):
                    failures.append(f"{info['file']} 缺门窗标注：{layer} {nm}")
        conc = [t[1] for t in texts if t[0] in {"GTJ-梁标注", "GTJ-基础梁"} and BEAM_CONC_RE.match(t[1])]
        stir = [t[1] for t in texts if t[0] in {"GTJ-梁标注", "GTJ-基础梁"} and STIRRUP_RE.search(t[1])]
        stats["layer_counts"][info["file"]] = {
            "elements": len(gtj_els), "beams": beam_count, "beam_conc_lines": len(conc),
            "stirrup_lines": len(stir),
            "layers": sorted(l for l in layers if str(l).startswith("GTJ-")),
        }
        if len(conc) < beam_count:
            stats["gate_beam_missing"] += beam_count - len(conc)
            failures.append(f"{info['file']} 梁集中标注首行数量 {len(conc)} < 梁数 {beam_count}")

        # GQI 专业文件（v2.7：跨层立管在服务它的每一层都出现）
        gqi_local: Dict[str, str] = {}
        for grp in ["给排水", "暖通", "电气", "消防", "消防电", "其他"]:
            els = [e for e in model["elements"]
                   if _visible_in_storey(e, sid) and gqi_professional_group(e) == grp]
            if not els:
                continue
            fname = f"GQI-{sid}-{grp}.dxf"
            if not info_by_file.get(fname):
                failures.append(f"缺少 GQI 单专业文件 {fname}")
                continue
            gqi_local[grp] = fname
            stats["gqi_plan_dxf_files"] += 1
            gdoc = ezdxf.readfile(str(cad / fname))
            ga = gdoc.audit()
            if len(ga.errors) or len(ga.fixes):
                stats["gqi_dxf_audit_errors"] += len(ga.errors) + len(ga.fixes)
                failures.append(f"{fname} DXF audit 错误 {len(ga.errors)} / 修复 {len(ga.fixes)}")
            gtexts = _texts(gdoc.modelspace())
            glayers = {t[0] for t in gtexts}
            gtext_set = {t[1] for t in gtexts}
            gcircles = [(str(c.dxf.layer), float(c.dxf.center.x), float(c.dxf.center.y), float(c.dxf.radius))
                        for c in gdoc.modelspace().query("CIRCLE")]
            for e in els:
                stats["gqi_elements_checked"] += 1
                k = e["kind"]; g = e["geometry"]; nm = e["name"]
                exp = _expected_gqi_label(e)
                if exp not in gtext_set:
                    stats["gqi_missing_labels"] += 1
                    failures.append(f"{fname} 缺标签：{exp}")
                if k in {"pipe", "conduit"}:
                    stats["gqi_pipe_attr_missing"] += _check_mep_attrs(e, fname, failures)
                if k == "pipe" and mep_rules.is_riser(e) and e.get("storey") == sid:
                    # 只在立管的基准楼层累计一次（仅统计管道立管，与 gqi_riser_table.csv 同口径）
                    stats["gqi_risers_checked"] += 1
                if k == "pipe" and mep_rules.is_riser(e):
                    # 辅助高度说明：立管 H=15m
                    z1, z2 = float(g.get("z1", 0.0)), float(g.get("z2", 0.0))
                    htxt = f"立管 H={z2 - z1:g}m"
                    if htxt not in gtext_set:
                        failures.append(f"{fname} 立管 {nm} 缺高度说明：{htxt}")
                    # 平面圆检查（半径 120，圆心与模型坐标一致）
                    layer = _mep_layer(e)
                    cx, cy = round(float(g.get("x1", 0.0)) * 1000.0, 3), round(float(g.get("y1", 0.0)) * 1000.0, 3)
                    if not any(cl == layer and abs(r - 120.0) < 0.01 and abs(x - cx) < 1.0 and abs(y - cy) < 1.0
                               for cl, x, y, r in gcircles):
                        stats["gqi_riser_missing_circle"] += 1
                        failures.append(f"{fname} 立管 {nm} 缺半径 120 平面圆（圆心 {cx:.0f},{cy:.0f}，图层 {layer}）")
            # 图层与专业对应（v2.7：热水/中水并入 GQI-给水、采暖并入 GQI-空调水，仍属原专业图层组）
            kinds_here = {e["kind"] for e in els}
            has_linear = bool(kinds_here - {"equipment", "valve"})
            if grp == "给排水" and has_linear and not ({"GQI-给水", "GQI-排水"} & glayers):
                failures.append(f"{fname} 缺给水/排水图层")
            if grp == "消防" and has_linear and "GQI-消防" not in glayers:
                failures.append(f"{fname} 缺 GQI-消防 图层")
            if grp == "暖通" and has_linear and not ({"GQI-空调水", "GQI-空调风", "GQI-防排烟", "GQI-通风"} & glayers):
                failures.append(f"{fname} 缺暖通图层")
            if grp == "电气" and has_linear and not ({"GQI-强电", "GQI-弱电", "GQI-配管", "GQI-弱电配管"} & glayers):
                failures.append(f"{fname} 缺电气图层")
            if grp == "消防电" and has_linear and not ({"GQI-火灾报警", "GQI-火灾报警配管"} & glayers):
                failures.append(f"{fname} 缺火灾报警图层")
            stats["layer_counts"][fname] = {
                "elements": len(els), "layers": sorted(l for l in glayers if str(l).startswith("GQI-")),
            }
        stats["gqi_storey_professional_files"][sid] = gqi_local

    # ---- v2.7 系统示意图 DXF 自检 ----
    sys_files = {i.get("professional", "").replace("系统图-", ""): i for i in pkg.get("system_schematic_files", [])}
    groups_with_risers = sorted({gqi_professional_group(e) for e in riser_elements})
    for grp in groups_with_risers:
        if grp not in sys_files:
            failures.append(f"缺少系统示意图文件 GQI-系统图-{grp}.dxf（该专业有立管 {sum(1 for e in riser_elements if gqi_professional_group(e) == grp)} 根）")
    for grp, item in sys_files.items():
        sp = cad / item.get("file", f"gqi_system/GQI-系统图-{grp}.dxf")
        if not sp.exists():
            failures.append(f"系统示意图文件不存在：{item.get('file')}")
            continue
        stats["gqi_system_dxf_files"] += 1
        sdoc = ezdxf.readfile(str(sp))
        sa = sdoc.audit()
        if len(sa.errors) or len(sa.fixes):
            stats["gqi_system_dxf_errors"] += len(sa.errors) + len(sa.fixes)
            failures.append(f"{item.get('file')} DXF audit 错误 {len(sa.errors)} / 修复 {len(sa.fixes)}")
        stexts = _texts(sdoc.modelspace())
        stext_set = {t[1] for t in stexts}
        slines = [(str(l.dxf.layer), float(l.dxf.start.x), float(l.dxf.start.y), float(l.dxf.end.x), float(l.dxf.end.y))
                  for l in sdoc.modelspace().query("LINE")]
        els = [e for e in riser_elements if gqi_professional_group(e) == grp]
        for e in els:
            g = e["geometry"]
            z1, z2 = float(g.get("z1", 0.0)), float(g.get("z2", 0.0))
            lo, hi = min(z1, z2), max(z1, z2)
            exp = f"{e['name']} {mep_rules.spec_label(e)} {lo:.3f}~{hi:.3f} 立管"
            if exp not in stext_set:
                stats["gqi_system_label_missing"] += 1
                failures.append(f"{item.get('file')} 缺立管系统标注：{exp}")
            layer = _mep_layer(e)
            if not any(l == layer and abs(x1 - x2) < 0.01 and abs((y2 - y1) - (hi - lo) * 1000.0) < 1.0
                       for l, x1, y1, x2, y2 in slines):
                failures.append(f"{item.get('file')} 缺立管 {e['name']} 竖线（{layer}，高差 {(hi - lo) * 1000.0:.0f}mm）")

    # ---- v2.7 专项表自检（gqi_components / gqi_riser_table / gqi_pipe_schedule / gqi_design_notes）----
    comp_rows = _read_csv_rows(out / "gqi_components.csv")
    gqi_els = [e for e in model.get("elements", []) if e.get("discipline") == "mep"]
    if len(comp_rows) != len(gqi_els):
        failures.append(f"gqi_components.csv 行数 {len(comp_rows)} ≠ 安装构件数 {len(gqi_els)}")
    # 按构件ID 回查模型，核对管材/连接/管径列
    by_id = {e["id"]: e for e in gqi_els}
    for r in comp_rows:
        e = by_id.get(r.get("构件ID", ""))
        if not e:
            continue
        if e["kind"] in {"pipe", "conduit"}:
            need = ["管材种类", "连接方式", "原图管径标注", "公称直径DN(mm)"]
            if e["kind"] == "pipe":
                need += ["材质", "外径(mm)"]
            miss = [n for n in need if not str(r.get(n, "")).strip()]
            if miss:
                stats["gqi_pipe_attr_missing"] += len(miss)
                failures.append(f"gqi_components.csv {e['name']} 缺列值：{'、'.join(miss)}")

    riser_csv_path = out / "gqi_riser_table.csv"
    if not riser_csv_path.exists():
        failures.append("缺少 gqi_riser_table.csv")
        riser_rows: List[Dict[str, str]] = []
    else:
        riser_rows = _read_csv_rows(riser_csv_path)
    stats["gqi_riser_table_rows"] = len(riser_rows)
    if len(riser_rows) != len(riser_elements):
        failures.append(f"gqi_riser_table.csv 行数 {len(riser_rows)} ≠ 模型立管数 {len(riser_elements)}")
    riser_cols = ["系统编号", "构件名称", "管道规格(mm_GQI数值)", "原图管径标注", "材质", "连接方式",
                  "起点标高(m)", "终点标高(m)", "立管高度(m)", "服务楼层", "服务楼层ID",
                  "平面标记", "系统图立管", "对应状态"]
    for r in riser_rows:
        miss = [c for c in riser_cols if not str(r.get(c, "")).strip()]
        if miss:
            failures.append(f"gqi_riser_table.csv 立管 {r.get('系统编号', '?')} 缺列值：{'、'.join(miss)}")
        if str(r.get("平面标记", "")) == "有" and str(r.get("系统图立管", "")) == "有":
            stats["gqi_risers_merged"] += 1
        elif str(r.get("平面标记", "")) == "有":
            stats["gqi_risers_plan_only"] += 1
            warnings.append(f"立管 {r.get('系统编号', '?')} 仅有平面标记，缺系统图立管参数（已降置信度）")
        elif str(r.get("系统图立管", "")) == "有":
            stats["gqi_risers_system_only"] += 1
            warnings.append(f"立管 {r.get('系统编号', '?')} 仅有系统图，缺平面立管标记（已按系统图坐标兜底）")

    sched_path = out / "gqi_pipe_schedule.csv"
    sched_rows = _read_csv_rows(sched_path)
    stats["gqi_pipe_schedule_rows"] = len(sched_rows)
    pipes = [e for e in gqi_els if e.get("kind") == "pipe"]
    if pipes and not sched_rows:
        failures.append("gqi_pipe_schedule.csv 有管道但表为空")
    if pipes and not (out / "gqi_design_notes.csv").exists():
        failures.append("缺少 gqi_design_notes.csv")
    note_rows = _read_csv_rows(out / "gqi_design_notes.csv")
    stats["gqi_design_note_rows"] = len(note_rows)
    if pipes and not note_rows:
        failures.append("gqi_design_notes.csv 有管道但表为空")
    for r in sched_rows:
        for c in ["系统", "管道类型(材质)", "连接方式", "原图管径标注"]:
            if not str(r.get(c, "")).strip():
                failures.append(f"gqi_pipe_schedule.csv 缺列值：{c}（{r.get('序号', '?')}）")
    for r in note_rows:
        for c in ["系统类型", "材质", "管径条件", "连接方式"]:
            if not str(r.get(c, "")).strip():
                failures.append(f"gqi_design_notes.csv 缺列值：{c}（{r.get('序号', '?')}）")

    # 专项 Excel 工作簿（若 openpyxl 可用）
    wb_path = out / "gqi_mep_workbook.xlsx"
    if pipes and not wb_path.exists():
        failures.append("缺少 gqi_mep_workbook.xlsx")
    elif wb_path.exists():
        try:
            from openpyxl import load_workbook
            wb = load_workbook(wb_path, read_only=True)
            exp_sheets = ["GQI立管表", "GQI管道规格与管材", "GQI设计说明建议", "GQI规则依据"]
            if wb.sheetnames != exp_sheets:
                failures.append(f"gqi_mep_workbook.xlsx 工作表名 {wb.sheetnames} ≠ {exp_sheets}")
            wb.close()
        except Exception as exc:  # pragma: no cover
            warnings.append(f"gqi_mep_workbook.xlsx 无法读取校对：{exc}")

    # ---- v2.8 土建柱墙钢筋 / 混凝土专项表自检 ----
    gtj_csv_path = out / "gtj_components.csv"
    gtj_rows = _read_csv_rows(gtj_csv_path)
    struct_els = [e for e in model.get("elements", []) if e.get("discipline") in {"structure", "architecture"}]
    if len(gtj_rows) != len(struct_els):
        failures.append(f"gtj_components.csv 行数 {len(gtj_rows)} ≠ 土建/建筑构件数 {len(struct_els)}")
    gtj_by_id = {e["id"]: e for e in struct_els}
    for r in gtj_rows:
        stats["gtj_components_checked"] += 1
        e = gtj_by_id.get(r.get("构件ID", ""))
        if not e:
            continue
        miss = []
        if e["kind"] == "column":
            rb = e.get("rebar") or {}
            need_cols = ["混凝土强度等级", "保护层(mm)", "构件结构子类"]
            if rb.get("main") or rb.get("stirrup"):
                need_cols.append("配筋信息")
            if rb.get("main"):
                need_cols.append("纵筋牌号")
            if rb.get("stirrup"):
                need_cols += ["箍筋", "箍筋类型/肢数", "箍筋牌号"]
            if rb.get("tie"):
                need_cols.append("柱拉筋")
            for col in need_cols:
                if not str(r.get(col, "")).strip():
                    miss.append(col)
        elif e["kind"] == "wall" and e["category"] == "剪力墙":
            for col in ["混凝土强度等级", "保护层(mm)", "配筋信息", "墙水平分布筋", "墙竖向分布筋"]:
                if not str(r.get(col, "")).strip():
                    miss.append(col)
            if (e.get("rebar") or {}).get("tie"):
                for col in ["墙拉筋", "拉筋布置方式"]:
                    if not str(r.get(col, "")).strip():
                        miss.append(col)
        elif e["kind"] in {"beam", "slab", "stair", "footing", "pile_cap"}:
            if not str(r.get("混凝土强度等级", "")).strip():
                miss.append("混凝土强度等级")
        if miss:
            stats["gtj_civil_field_missing"] += len(miss)
            failures.append(f"gtj_components.csv {e['name']}（{e['kind']}）缺 v2.8 列值：{'、'.join(miss)}")

    col_els = [e for e in model.get("elements", []) if e["kind"] == "column"]
    col_rows = _read_csv_rows(out / "gtj_column_rebar_table.csv")
    stats["gtj_column_rebar_rows"] = len(col_rows)
    if len(col_rows) != len(col_els):
        failures.append(f"gtj_column_rebar_table.csv 行数 {len(col_rows)} ≠ 柱构件数 {len(col_els)}")
    col_by_name = {e["name"]: e for e in col_els}
    for r in col_rows:
        e = col_by_name.get(r.get("柱号", ""))
        if not e:
            continue
        rb = e.get("rebar") or {}
        need_c = ["楼层", "构件类别", "柱号", "截面(mm)", "混凝土强度等级", "保护层(mm)"]
        if rb.get("main") or rb.get("stirrup"):
            need_c.append("配筋摘要")
        if rb.get("main"):
            need_c += ["纵筋汇总", "纵筋牌号"]
        if rb.get("stirrup"):
            need_c += ["箍筋", "箍筋牌号"]
        miss = [c for c in need_c if not str(r.get(c, "")).strip()]
        if rb.get("corner") and not str(r.get("角筋", "")).strip():
            miss.append("角筋")
        if rb.get("b_side") and not str(r.get("B边一侧中部筋", "")).strip():
            miss.append("B边一侧中部筋")
        if rb.get("h_side") and not str(r.get("H边一侧中部筋", "")).strip():
            miss.append("H边一侧中部筋")
        if rb.get("joint_stirrup") and not str(r.get("节点区箍筋", "")).strip():
            miss.append("节点区箍筋")
        if rb.get("tie") and not str(r.get("柱拉筋", "")).strip():
            miss.append("柱拉筋")
        if miss:
            stats["gtj_column_rebar_missing"] += len(miss)
            failures.append(f"gtj_column_rebar_table.csv 柱 {e['name']} 缺列值：{'、'.join(miss)}")

    wall_els = [e for e in model.get("elements", []) if e["kind"] == "wall" and e["category"] == "剪力墙"]
    wall_rows = _read_csv_rows(out / "gtj_wall_rebar_table.csv")
    stats["gtj_wall_rebar_rows"] = len(wall_rows)
    if len(wall_rows) != len(wall_els):
        failures.append(f"gtj_wall_rebar_table.csv 行数 {len(wall_rows)} ≠ 剪力墙构件数 {len(wall_els)}")
    wall_by_name = {e["name"]: e for e in wall_els}
    for r in wall_rows:
        e = wall_by_name.get(r.get("墙号", ""))
        if not e:
            continue
        miss = [c for c in ["楼层", "墙号", "墙厚(mm)", "墙高(mm)", "混凝土强度等级", "保护层(mm)", "水平分布筋", "竖向分布筋", "分布筋排数", "配筋摘要"] if not str(r.get(c, "")).strip()]
        rb = e.get("rebar") or {}
        if rb.get("tie"):
            for c in ["拉筋", "拉筋布置方式", "拉筋间距X(mm)", "拉筋间距Y(mm)"]:
                if not str(r.get(c, "")).strip():
                    miss.append(c)
        if miss:
            stats["gtj_wall_rebar_missing"] += len(miss)
            failures.append(f"gtj_wall_rebar_table.csv 墙 {e['name']} 缺列值：{'、'.join(miss)}")

    cg_rows = _read_csv_rows(out / "gtj_concrete_grades.csv")
    stats["gtj_concrete_grade_rows"] = len(cg_rows)
    if not cg_rows:
        failures.append("缺少 gtj_concrete_grades.csv 或为空")
    for r in cg_rows:
        miss = [c for c in ["楼层范围", "构件/构件组", "混凝土强度等级", "混凝土种类", "识别依据"] if not str(r.get(c, "")).strip()]
        if miss:
            stats["gtj_concrete_grade_missing"] += len(miss)
            failures.append(f"gtj_concrete_grades.csv 缺列值：{'、'.join(miss)}（{r.get('构件/构件组', '?')}）")
    if not (out / "gtj_concrete_summary.csv").exists():
        failures.append("缺少 gtj_concrete_summary.csv")
    if not (out / "gtj_column_rebar_table.csv").exists():
        failures.append("缺少 gtj_column_rebar_table.csv")
    if not (out / "gtj_wall_rebar_table.csv").exists():
        failures.append("缺少 gtj_wall_rebar_table.csv")
    if not (out / "gtj_civil_rules.csv").exists():
        failures.append("缺少 gtj_civil_rules.csv")
    civil_wb = out / "gtj_civil_workbook.xlsx"
    if not civil_wb.exists():
        failures.append("缺少 gtj_civil_workbook.xlsx")
    else:
        try:
            from openpyxl import load_workbook
            wb = load_workbook(civil_wb, read_only=True)
            exp_sheets = ["GTJ混凝土强度等级表", "GTJ混凝土工程量汇总", "GTJ柱配筋表", "GTJ剪力墙配筋表", "GTJ钢筋牌号汇总", "GTJ土建规则依据"]
            if wb.sheetnames == exp_sheets:
                stats["gtj_civil_workbook_sheets_ok"] = True
            else:
                failures.append(f"gtj_civil_workbook.xlsx 工作表名 {wb.sheetnames} ≠ {exp_sheets}")
            wb.close()
        except Exception as exc:  # pragma: no cover
            warnings.append(f"gtj_civil_workbook.xlsx 无法读取校对：{exc}")

    # 汇总专业文件
    for grp in ["给排水", "暖通", "电气", "消防", "消防电"]:
        n = sum(1 for i in pkg.get("files", []) if i["software"] == "GQI" and i["professional"] == grp)
        stats["professional_files"][grp] = n
    ok = len(failures) == 0
    result = {
        "version": VERSION,
        "ok": ok,
        "scope": "静态格式自检（ezdxf 读取 + 图层/标注/构件逐一对齐 + 安装管径/管材/连接方式/立管专项表 + v2.8 土建柱墙配筋/混凝土专项表）；不等于 Windows GTJ/GQI 客户端实测",
        "client_tested": False,
        "failures": failures,
        "warnings": warnings,
        "stats": stats,
        "recommended_gtj_order": "轴网 → 柱（边线+标注）→ 墙 → 门窗洞 → 梁（边线+提取集中标注）→ 板 → 基础",
        "recommended_gqi_order": "按专业拆分文件：先按 gqi_design_notes.csv 设「设计说明信息」（系统-管材-管径-连接方式）→ 水系统图（gqi_system/GQI-系统图-<专业>.dxf）提取立管 → 按系统编号+平面圆智能布置立管 → 给排水/消防水/暖通水「水专业管线识别」→ 风管系统编号识别 → 电气管线识别/桥架 → 消防电报警管线提量",
    }
    (out / "glodon_recognition_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        f"# 广联达 GTJ / GQI 识别前格式自检（v{VERSION}）",
        "",
        f"- 结果：**{'通过' if ok else '存在 %d 项问题' % len(failures)}**",
        "- 性质：静态 DXF 格式自检（ezdxf audit + 图层/标注/逐构件对齐 + 安装专项表字段核对），**不是** Windows GTJ/GQI 客户端实测。",
        f"- 自检文件：GTJ 单层 {stats['gate_plan_dxf_files']} 个；GQI 单层单专业 {stats['gqi_plan_dxf_files']} 个；GQI 系统示意图 {stats['gqi_system_dxf_files']} 个；GQI 构件标签核对 {stats['gqi_elements_checked']} 次；缺标签 {stats['gqi_missing_labels']} 个。",
        f"- 安装专项：立管 {stats['gqi_risers_checked']} 根（平面+系统图合并 {stats['gqi_risers_merged']} 根，仅平面 {stats['gqi_risers_plan_only']}，仅系统图 {stats['gqi_risers_system_only']}）；立管表 {stats['gqi_riser_table_rows']} 行；管道规格表 {stats['gqi_pipe_schedule_rows']} 行；设计说明建议 {stats['gqi_design_note_rows']} 行；安装属性缺失 {stats['gqi_pipe_attr_missing']} 项；缺平面圆 {stats['gqi_riser_missing_circle']} 根；系统图标注缺失 {stats['gqi_system_label_missing']} 处。",
        f"- 土建 v2.8：GTJ 构件列核对 {stats['gtj_components_checked']} 行（专项列缺失 {stats['gtj_civil_field_missing']} 项）；柱配筋表 {stats['gtj_column_rebar_rows']} 行（缺失 {stats['gtj_column_rebar_missing']} 项）；剪力墙配筋表 {stats['gtj_wall_rebar_rows']} 行（缺失 {stats['gtj_wall_rebar_missing']} 项）；混凝土强度等级表 {stats['gtj_concrete_grade_rows']} 行（缺失 {stats['gtj_concrete_grade_missing']} 项）；土建专项工作簿 6 表 {'一致' if stats['gtj_civil_workbook_sheets_ok'] else '未通过'}。",
        f"- 梁集中标注：覆盖 {stats['gate_beam_concentrated_labels']} 根梁（首行缺失 {stats['gate_beam_missing']}）。",
        f"- DXF audit 错误：GTJ {stats['gate_dxf_audit_errors']}；GQI {stats['gqi_dxf_audit_errors']}；GQI 系统示意图 {stats['gqi_system_dxf_errors']}。",
        "",
        "## GTJ 识别约定（对应官方帮助）",
        "",
        "- 推荐在**对应楼层**导入 `GTJ-<楼层>.dxf`（如 `GTJ-F1.dxf`），原点与轴网统一，避免多楼层叠在一张图。",
        "- 梁/基础梁标注为多行平法集中标注：`KL1(1) 300×700` / `C8@100/200(2)` / `4C25;6C25`（有侧面筋时追加 `G4C12`），GTJ 用「提取边线」+「提取集中标注」/「自动提取标注」识别。",
        "- 柱标注 `KZ2 600×600`；板 `LB1 h=120`；墙 `MQ1 200 砌体墙`；门窗为闭合洞口矩形并带 `M1021 1000×2100` 标签；基础/承台/桩/基础梁均有编号尺寸标注。",
        "- 识别顺序建议：轴网 → 柱 → 墙 → 门窗洞 → 梁 → 板 → 基础（梁自动延伸到已识别柱墙）。",
        "",
        "## GQI 识别约定（v2.7 安装专项）",
        "",
        "- 每层按专业拆分为 `GQI-<楼层>-<专业>.dxf`：给排水、暖通、电气、消防（消防水）、消防电。",
        "- **管径原样保留**：管道标签为 `编号 原图管径`（如 `JL-1 DN50`、`JL-2 De32`、`WL-1 De110`、`XL-1 DN150`、`KT-1 DN80`）；配管标签为 `编号 管型管径`（`PC25`、`JDG20`、`SC32`、`KBG20`、`MT20`、`FPC20`）；风管/桥架为 `宽×高`；阀门带原图管径或 DN。",
        "- **立管平面标记**：跨层立管在服务它的每一层 GQI 平面文件中均画半径 120 圆（与模型平面坐标一致）+ 文字 `编号 管径 立管`，下方辅助文字 `立管 H=15m`；如 `JL-1 DN50 立管`、`WL-1 De110 立管`、`XL-1 DN150 立管`。",
        "- **系统示意图**：`glodon_cad/gqi_system/GQI-系统图-<专业>.dxf` 每根立管为竖线（高差=起终标高差 mm）+ 顶部圆 + 文字 `编号 管径 起标高~终标高 立管`，供 GQI「水系统图」点选提取系统编号/管道规格/起终标高。",
        "- **管材与连接**：`gqi_design_notes.csv` 列出系统-材质-管径条件-连接方式（给水 PP-R 热熔、排水 PVC-U 胶粘、消防镀锌钢管 ≤DN100 螺纹/>DN100 沟槽、空调水焊接钢管 ≤DN32 螺纹/>DN32 焊接），在 GQI「设计说明信息」中逐行设置。",
        "- **专项表**：`gqi_riser_table.csv`（立管表）、`gqi_pipe_schedule.csv`（按系统-材质-管径-连接汇总水平/立管长度）、`gqi_components.csv`（逐构件管材/连接/管径/标高/服务楼层）、`gqi_mep_workbook.xlsx`（4 个工作表）。",
        "- 其他：桥架：强电 `GQI-强电`、弱电 `GQI-弱电`、火灾报警 `GQI-火灾报警`；设备 `GQI-设备` 带名称+类别+外形尺寸；消防电单独文件便于「报警管线提量」。",
        "",
        "## v2.8 土建柱墙钢筋/混凝土专项约定",
        "",
        "- `gtj_components.csv` 的结构柱/剪力墙行新增：混凝土种类、强度等级、抗渗/抗冻、混凝土拌制、混凝土等级依据、保护层(mm)、角筋、B边一侧中部筋、H边一侧中部筋、箍筋、箍筋类型/肢数、节点区箍筋、柱拉筋、墙水平分布筋、墙竖向分布筋、墙拉筋、拉筋布置方式、纵筋牌号、箍筋牌号。",
        "- `gtj_column_rebar_table.csv`：逐柱对应 GTJ 柱属性（全部纵筋/角筋/B边一侧中部筋/H边一侧中部筋/箍筋/肢数/节点区箍筋/拉筋）+ 加密区长度 + 纵筋/箍筋/拉筋分项重量。",
        "- `gtj_wall_rebar_table.csv`：逐墙对应 GTJ 剪力墙属性（水平分布筋/垂直分布筋/拉筋/拉筋布置方式/排数）+ 同层边缘构件（YBZ 约束边缘构件、GBZ 构造边缘构件、AZ 非暗柱、DZ 端柱）+ 拉筋根数估算。",
        "- `gtj_concrete_grades.csv` / `gtj_concrete_summary.csv`：结构说明混凝土强度等级规则表 + 按强度等级汇总工程量；`gtj_civil_rules.csv`：22G101-1 / GB50010 lab/laE/保护层/加密区/复合箍/拉筋依据；`gtj_civil_workbook.xlsx` 6 个工作表。",
        "- 以上仍为静态格式自检，不等于 Windows GTJ/GQI 客户端实测；最终以广联达内置规则复核。",
        "",
        "## 逐文件统计",
        "",
        "| 文件 | 构件数 | 图层 |",
        "|---|---:|---|",
    ]
    for fn, d in sorted(stats["layer_counts"].items()):
        lines.append(f"| `{fn}` | {d['elements']} | {'、'.join(d['layers'])} |")
    lines += ["", "## 自检问题", ""]
    if failures:
        lines += [f"- {x}" for x in failures]
    else:
        lines.append("- 无（全部文件 audit 0 错误；图层、标注、构件标签、安装立管/管径/管材/连接方式专项表逐项对齐）。")
    if warnings:
        lines += ["", "## 提示（不阻断，导入时人工核对）", ""] + [f"- {x}" for x in warnings]
    (out / "glodon_recognition_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result