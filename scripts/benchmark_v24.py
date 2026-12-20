#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""benchmark_v24.py — 可复现的 v2.4.0 CAD→模型耗时/识别统计基准（含图纸范围门控）。

对 11 张“真实施工图风格（脏数据）”、63 张复杂综合楼、26 张范围门控/误判陷阱三套图纸，依次计时：
  生成 DXF → cad_segmenter 分割 → cad_extract 提取 → model_builder 建模（默认快速 IFC 校验）。
输出 JSON 与 Markdown 表，便于对比不同机器/版本；不包含 Windows 客户端操作耗时。

用法：python3 scripts/benchmark_v24.py [--out /tmp/cad_v24_benchmark]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
SEG = ROOT / "skills/cad-drawing-segmenter/scripts/cad_segmenter.py"
EXTRACT = ROOT / "skills/cad-building-modeler/scripts/cad_extract.py"
BUILDER = ROOT / "skills/cad-building-modeler/scripts/model_builder.py"


def run(cmd):
    t0 = time.perf_counter()
    p = subprocess.run([PY] + [str(c) for c in cmd], cwd=str(ROOT), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True)
    dt = round(time.perf_counter() - t0, 3)
    if p.returncode != 0:
        raise RuntimeError(f"命令失败：{' '.join(map(str, cmd))}\n{p.stderr[-2000:]}")
    return dt, p.stdout.strip()


def bench_one(name, generator, base, extra_builder_args=()):
    work = base / name
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    dxf = work / f"{name}.dxf"
    seg_dir = work / "seg"
    spec = work / "model_spec.json"
    model_out = work / "model"
    t_gen, _ = run([generator, "--out", dxf])
    t_seg, _ = run([SEG, "--input", dxf, "--out", seg_dir, "--quiet"])
    t_ext, _ = run([EXTRACT, "--segment-dir", seg_dir, "--out", spec])
    t_mod, _ = run([BUILDER, "--spec", spec, "--out", model_out, "--quiet", *extra_builder_args])
    seg = json.loads((seg_dir / "result.json").read_text(encoding="utf-8"))
    sp = json.loads(spec.read_text(encoding="utf-8"))
    ex = sp["meta"]["extraction"]
    rec = ex.get("recognition", {})
    rm = json.loads((model_out / "revit_handoff/revit_handoff.json").read_text(encoding="utf-8"))
    ga = json.loads((model_out / "glodon/glodon_recognition_check.json").read_text(encoding="utf-8"))
    return {
        "fixture": name,
        "sheets": len(seg.get("sheets", [])),
        "elements": ex["elements"],
        "unmatched": ex["unmatched_count"],
        "categories": len({e["category"] for e in sp["elements"]}),
        "methods": rec.get("methods", {}),
        "multiline_clusters": rec.get("multiline_clusters", 0),
        "original_annotations": rec.get("original_annotations", 0),
        "low_confidence": rec.get("low_confidence_count", 0),
        "rejected_labels": (rec.get("sheet_scope") or {}).get("rejected_labels", 0),
        "skipped_sheets": len((rec.get("sheet_scope") or {}).get("skipped_sheets", [])),
        "restricted_sheets": len((rec.get("sheet_scope") or {}).get("restricted_sheets", [])),
        "text_inferred_roles": (rec.get("sheet_scope") or {}).get("text_inferred_roles", 0),
        "ifc_validation_mode": rm["ifc_check"].get("validation_mode"),
        "ifc_errors": len(rm["ifc_check"].get("validation_errors", [])),
        "ready_for_revit": rm.get("ready_for_revit"),
        "glodon_audit_ok": ga.get("ok"),
        "seconds": {"generate": t_gen, "segment": t_seg, "extract": t_ext, "model_builder": t_mod,
                    "total": round(t_gen + t_seg + t_ext + t_mod, 3)},
    }


def main():
    ap = argparse.ArgumentParser(description="v2.4.0 基准：真实风格 11 张 + 复杂综合楼 63 张 + 范围门控 26 张")
    ap.add_argument("--out", default="/tmp/cad_v24_benchmark")
    ap.add_argument("--strict-ifc", action="store_true", help="model_builder 启用完整 EXPRESS 校验（默认快速模式）")
    args = ap.parse_args()
    base = Path(args.out)
    base.mkdir(parents=True, exist_ok=True)
    extra = ("--strict-ifc",) if args.strict_ifc else ()
    rows = [
        bench_one("realworld_building", ROOT / "skills/cad-building-modeler/scripts/make_realworld_building_dxf.py", base, extra),
        bench_one("complex_building", ROOT / "skills/cad-building-modeler/scripts/make_complex_building_dxf.py", base, extra),
        bench_one("scope_guard", ROOT / "skills/cad-building-modeler/scripts/make_scope_guard_dxf.py", base, extra),
    ]
    (base / "benchmark.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print("| 图纸集 | 张数 | 构件 | 拦截标注 | 跳过图 | 类别 | 分割 s | 提取 s | 建模 s | 合计 s |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        s = r["seconds"]
        print(f"| {r['fixture']} | {r['sheets']} | {r['elements']} | {r['rejected_labels']} | {r['skipped_sheets']} | {r['categories']} | "
              f"{s['segment']:.3f} | {s['extract']:.3f} | {s['model_builder']:.3f} | {s['total']:.3f} |")
    print(f"JSON：{base / 'benchmark.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
