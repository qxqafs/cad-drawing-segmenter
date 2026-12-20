#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pdf_segmenter.py — PDF 图纸按页分类 + 拆分（可选依赖 PyMuPDF）

适用场景：设计院发来的“整套图纸 PDF”（矢量 PDF，文字可提取）。
  - 每页当作一张图纸：抽取整页文字 + 右下角图签区文字 → 复用 cad_rules 分类
  - 按“专业_楼层_图种”拆成单页 PDF，输出 result.json / catalog.csv / report.md
扫描件（图片型 PDF）提取不到文字时会标记 needs_review，应转图片交给视觉模型复核。

依赖：pip install pymupdf
用法：python pdf_segmenter.py --input 图纸.pdf --out ./out
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cad_rules  # noqa: E402
import cad_relations  # noqa: E402
from cad_rules import TextItem, classify_fields  # noqa: E402


def _require_fitz():
    try:
        import pymupdf as fitz  # type: ignore
        return fitz
    except Exception:
        try:
            import fitz  # type: ignore
            return fitz
        except Exception as ex:  # pragma: no cover
            raise ImportError("PDF 处理需要 PyMuPDF，请执行: pip install pymupdf") from ex


def process_pdf(pdf_path: Path, out_dir: Path, args: Any = None) -> Dict[str, Any]:
    fitz = _require_fitz()
    import cad_segmenter as seg  # 复用 safe_filename / 报告函数

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    no_export = bool(getattr(args, "no_export", False))
    template = getattr(args, "name_template", "{seq:02d}_{discipline}_{floor}_{drawing_type}")
    seg_dir = out_dir / "segments"
    if not no_export:
        seg_dir.mkdir(parents=True, exist_ok=True)

    sheets_meta: List[Dict[str, Any]] = []
    rel_payload: List[Dict[str, Any]] = []
    for i, page in enumerate(doc):
        rect = page.rect
        full_text = page.get_text("text") or ""
        # 图签通常在右下角：取右下 45% × 35% 区域
        clip = fitz.Rect(rect.x0 + rect.width * 0.55, rect.y0 + rect.height * 0.65, rect.x1, rect.y1)
        tb_text = page.get_text("text", clip=clip) or ""
        lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
        texts = [TextItem(text=ln, source="text") for ln in lines]
        for ln in [x.strip() for x in tb_text.splitlines() if x.strip()]:
            texts.append(TextItem(text=ln, height=10.0, source="title_field"))
        cls = classify_fields(texts, layers=[], blocks=[], layout_name=f"第{i + 1}页",
                              file_name=pdf_path.name, source_label="pdf_page")
        if not lines:
            cls["needs_review"] = True
            cls["conflicts"].append("本页无可用文字（可能为扫描件），需视觉复核")
            cls["reasoning"].append("⑥ 提示：PDF 页面未提取到文字，可能是扫描件或文字已转曲，请渲染为图片人工/视觉模型确认")

        export_rel = ""
        if not no_export:
            base = seg._format_name(template, i + 1, cls)
            out_pdf = seg_dir / f"{base}.pdf"
            n = 1
            while out_pdf.exists():
                n += 1
                out_pdf = seg_dir / f"{base}_{n}.pdf"
            single = fitz.open()
            single.insert_pdf(doc, from_page=i, to_page=i)
            single.save(str(out_pdf))
            single.close()
            export_rel = str(out_pdf.relative_to(out_dir))

        sheets_meta.append({
            "sheet_id": i + 1, "source": "pdf_page", "method": "pdf_page", "layout_name": f"第{i + 1}页",
            "in_frame": True, "bbox": [0, 0, round(rect.width, 1), round(rect.height, 1)],
            "entity_count": len(lines), "text_count": len(lines), "layers": [], "blocks": [],
            "export_file": export_rel, "classification": cls,
        })
        rel_payload.append({
            "sheet_id": i + 1,
            "title": cls.get("title") or "",
            "discipline": cls.get("discipline") or "",
            "floor": cls.get("floor") or "",
            "floor_key": cls.get("floor_key") or "",
            "drawing_type": cls.get("drawing_type") or "",
            "drawing_type_code": cls.get("drawing_type_code") or "",
            "element": cls.get("element") or "",
            "drawing_no": cls.get("drawing_no") or "",
            "building": cls.get("building") or "",
            "texts": [{"text": t.text, "x": 0.0, "y": 0.0} for t in texts],
            "layers": [], "blocks": [],
        })

    relations = None
    if not getattr(args, "no_relations", False):
        relations = cad_relations.analyze_relations(rel_payload)

    meta = {
        "tool": "cad-drawing-segmenter/pdf", "version": cad_rules.VERSION,
        "generated_at": seg._now(), "file_name": pdf_path.name, "input_path": str(pdf_path),
        "dxf_version": "pdf", "insunits": 0, "sheet_count": len(sheets_meta),
        "method_summary": "pdf_page",
    }
    result = {"meta": meta, "sheets": sheets_meta}
    if relations is not None:
        result["relations"] = {
            "summary": relations["summary"],
            "links": relations["links"],
            "missing": relations["missing"],
            "consistency": relations["consistency"],
        }
    stem = seg.safe_filename(pdf_path.stem, 60)
    if relations is not None:
        rel_text = json.dumps(relations, ensure_ascii=False, indent=2)
        (out_dir / f"{stem}.relations.json").write_text(rel_text, encoding="utf-8")
        (out_dir / "relations.json").write_text(rel_text, encoding="utf-8")
    (out_dir / f"{stem}.result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    seg.write_catalog_csv(out_dir / f"{stem}.catalog.csv", sheets_meta)
    seg.write_report_md(out_dir / f"{stem}.report.md", meta, sheets_meta, relations=relations)
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    seg.write_catalog_csv(out_dir / "catalog.csv", sheets_meta)
    seg.write_report_md(out_dir / "report.md", meta, sheets_meta, relations=relations)
    doc.close()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="PDF 图纸按页分类与拆分")
    ap.add_argument("--input", "-i", required=True)
    ap.add_argument("--out", "-o", default="./cad_output")
    ap.add_argument("--no-export", action="store_true")
    ap.add_argument("--no-relations", action="store_true", help="不做跨图关联与剖面↔配筋一致性核对")
    args = ap.parse_args()
    res = process_pdf(Path(args.input), Path(args.out), args)
    for s in res["sheets"]:
        c = s["classification"]
        print(f"{s['sheet_id']:02d} {c['discipline']} | {c['floor']} | {c['drawing_type']} | {c['title']} ({c['confidence']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())