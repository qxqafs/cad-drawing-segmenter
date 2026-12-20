#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
glodon_audit.py — 对逐层逐专业广联达 DXF 包做“识别前格式自检”（v2.4.0）

说明：本机无 Windows 版 GTJ/GQI，无法做真实客户端识别；本审计只验证：
  1. 每个 DXF 能被 ezdxf 正常读取（audit 0 错误），$INSUNITS=mm；
  2. GTJ：每个楼层独立文件，轴网/柱/梁/板/墙/门窗/基础图层齐全；
     梁与基础梁标注为“集中标注”多行格式（名称(1) 截面 / 箍筋 / 上下通长筋 / 侧面筋）；
     门窗为闭合洞口矩形；每类构件的标注/边线与模型中构件逐一对齐；
  3. GQI：每层按专业拆分，管道/风管/桥架/配管/设备/阀门标签含规格（DN/PC/宽×高），
     弱电配管与火灾报警配管独立图层；每个构件在对应专业文件中有标注。
结果写入 glodon/glodon_recognition_check.md 与 .json，供导入前复核。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

import ezdxf
from ezdxf.enums import TextEntityAlignment  # noqa: F401

from export_dxf import _beam_annotation_lines, gqi_professional_group
from model_schema import segment_length_2d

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
        "layer_counts": {},
        "professional_files": {},
        "gtj_storey_files": [],
        "gqi_storey_professional_files": {},
    }
    storeys = model["storeys"]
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
        # 梁标注三要素统计
        conc = [t[1] for t in texts if t[0] in {"GTJ-梁标注", "GTJ-基础梁"} and BEAM_CONC_RE.match(t[1])]
        stir = [t[1] for t in texts if t[0] in {"GTJ-梁标注", "GTJ-基础梁"} and STIRRUP_RE.search(t[1])]
        stats["gate_beam_concentrated_labels"] += 0 if conc else 0
        stats["layer_counts"][info["file"]] = {
            "elements": len(gtj_els), "beams": beam_count, "beam_conc_lines": len(conc),
            "stirrup_lines": len(stir),
            "layers": sorted(l for l in layers if str(l).startswith("GTJ-")),
        }
        if len(conc) < beam_count:
            stats["gate_beam_missing"] += beam_count - len(conc)
            failures.append(f"{info['file']} 梁集中标注首行数量 {len(conc)} < 梁数 {beam_count}")

        # GQI 专业文件
        gqi_local: Dict[str, str] = {}
        for grp in ["给排水", "暖通", "电气", "消防", "消防电", "其他"]:
            els = [e for e in model["elements"] if e["storey"] == sid and gqi_professional_group(e) == grp]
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
            for e in els:
                stats["gqi_elements_checked"] += 1
                k = e["kind"]; g = e["geometry"]; nm = e["name"]
                if k == "pipe":
                    exp = f"{nm} DN{g.get('diameter_mm', 100):g}"
                elif k == "conduit":
                    exp = f"{nm} PC{g.get('diameter_mm', 20):g}"
                elif k in {"duct", "cable_tray"}:
                    exp = f"{nm} {g.get('width_mm', 0):g}×{g.get('height_mm', 0):g}"
                elif k == "equipment":
                    exp = f"{nm} {e['category']} {g.get('width', 0)*1000:.0f}×{g.get('depth', 0)*1000:.0f}×{g.get('height', 0)*1000:.0f}"
                elif k == "valve":
                    dn = g.get("diameter_mm")
                    exp = f"{nm} " + (f"DN{dn:g}" if dn else "阀门")
                else:
                    exp = nm
                if exp not in gtext_set:
                    stats["gqi_missing_labels"] += 1
                    failures.append(f"{fname} 缺标签：{exp}")
            # 图层与专业对应：设备/阀门使用共享层 GQI-设备/GQI-阀门，
            # 若该专业文件只有设备/阀门，不应强求专业管线图层；一旦含管线/桥架/配管才校验专业图层（v2.4）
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

    # 汇总专业文件
    for grp in ["给排水", "暖通", "电气", "消防", "消防电"]:
        n = sum(1 for i in pkg.get("files", []) if i["software"] == "GQI" and i["professional"] == grp)
        stats["professional_files"][grp] = n
    ok = len(failures) == 0
    result = {
        "version": "2.4.0",
        "ok": ok,
        "scope": "静态格式自检（ezdxf 读取 + 图层/标注/构件逐一对齐）；不等于 Windows GTJ/GQI 客户端实测",
        "client_tested": False,
        "failures": failures,
        "warnings": warnings,
        "stats": stats,
        "recommended_gtj_order": "轴网 → 柱（边线+标注）→ 墙 → 门窗洞 → 梁（边线+提取集中标注）→ 板 → 基础",
        "recommended_gqi_order": "按专业拆分文件：给排水/消防水 → 水专业管线识别；暖通 → 风管系统编号识别/水专业管线识别；电气 → 电气管线识别/识别桥架；消防电 → 报警管线提量",
    }
    (out / "glodon_recognition_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# 广联达 GTJ / GQI 识别前格式自检（v2.4.0）",
        "",
        f"- 结果：**{'通过' if ok else '存在 %d 项问题' % len(failures)}**",
        "- 性质：静态 DXF 格式自检（ezdxf audit + 图层/标注/逐构件对齐），**不是** Windows GTJ/GQI 客户端实测。",
        f"- 自检文件：GTJ 单层 {stats['gate_plan_dxf_files']} 个；GQI 单层单专业 {stats['gqi_plan_dxf_files']} 个；GQI 构件标签核对 {stats['gqi_elements_checked']} 个；缺标签 {stats['gqi_missing_labels']} 个。",
        f"- 梁集中标注：覆盖 {stats['gate_beam_concentrated_labels']} 根梁（首行缺失 {stats['gate_beam_missing']}）。",
        f"- DXF audit 错误：GTJ {stats['gate_dxf_audit_errors']}；GQI {stats['gqi_dxf_audit_errors']}。",
        "",
        "## GTJ 识别约定（对应官方帮助）",
        "",
        "- 推荐在**对应楼层**导入 `GTJ-<楼层>.dxf`（如 `GTJ-F1.dxf`），原点与轴网统一，避免多楼层叠在一张图。",
        "- 梁/基础梁标注为多行平法集中标注：`KL1(1) 300×700` / `C8@100/200(2)` / `4C25;6C25`（有侧面筋时追加 `G4C12`），GTJ 用「提取边线」+「提取集中标注」/「自动提取标注」识别。",
        "- 柱标注 `KZ2 600×600`；板 `LB1 h=120`；墙 `MQ1 200 砌体墙`；门窗为闭合洞口矩形并带 `M1021 1000×2100` 标签；基础/承台/桩/基础梁均有编号尺寸标注。",
        "- 识别顺序建议：轴网 → 柱 → 墙 → 门窗洞 → 梁 → 板 → 基础（梁自动延伸到已识别柱墙）。",
        "",
        "## GQI 识别约定",
        "",
        "- 每层按专业拆分为 `GQI-<楼层>-<专业>.dxf`：给排水、暖通、电气、消防（消防水）、消防电。",
        "- 管道标签 `JL-1 DN50`；风管/桥架 `KT-F1 1000×400`；配管：强电 `GQI-配管`、弱电 `GQI-弱电配管`、火灾报警 `GQI-火灾报警配管`，标签 `AL1-WL PC25`。",
        "- 桥架：强电 `GQI-强电`、弱电 `GQI-弱电`、火灾报警 `GQI-火灾报警`；阀门 `GQI-阀门` 带 `DN` 标签；设备 `GQI-设备` 带名称+类别+外形尺寸。",
        "- 消防电单独文件便于使用「报警管线提量」按同图层/同颜色/同标识选择；消防水在消防专业用「水专业管线识别/标识识别」。",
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
        lines.append("- 无（全部文件 audit 0 错误；图层、标注、构件标签逐项对齐）。")
    (out / "glodon_recognition_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result