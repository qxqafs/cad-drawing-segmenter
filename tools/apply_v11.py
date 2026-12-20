#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_v11.py — 在 GitHub Actions 中把 v1.1 的规则/主程序改动打到 cad_rules.py 与 cad_segmenter.py（幂等）。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "skills/cad-drawing-segmenter/scripts/cad_rules.py"
SEG = ROOT / "skills/cad-drawing-segmenter/scripts/cad_segmenter.py"


def patch_rules():
    s = RULES.read_text(encoding="utf-8")
    if "struct_section" in s and 'VERSION = "1.1.0"' in s:
        return False
    s = s.replace('VERSION = "1.0.0"', 'VERSION = "1.1.0"', 1)

    old_rule = '    dict(code="struct_wall_column_plan", name="墙柱平法施工图（墙柱配筋图）", element="墙柱",'
    new_rule = (
        '    dict(code="struct_section", name="结构剖面图（配筋剖面）", element="剖面",\n'
        '         pattern=r"(?:结构|配筋|钢筋|梁|柱|墙)?剖面(?:配筋)?图|剖面配筋图|截面配筋图",\n'
        '         disciplines={"结构"}, priority=78),\n'
        + old_rule
    )
    assert old_rule in s, "rules anchor 1 not found"
    s = s.replace(old_rule, new_rule, 1)

    old_floor = '        elif element in {"基础", "桩", "承台"} or re.search(r"基础|桩|承台", drawing_type):'
    new_floor = (
        '        elif re.search(r"系统图|原理图|系统示意图", compact((title or "") + " " + (drawing_type or ""))) \\\n'
        '                or type_code == "generic_system":\n'
        '            floor_obj = {"key": "通用", "display": "通用（不区分楼层）", "kind": "universal", "source": "图种推断"}\n'
        '            reasoning.append("⑤ 楼层判定：系统图/原理图跨楼层表达，不按楼层出图 → 通用（推断）")\n'
        + old_floor
    )
    assert old_floor in s, "rules anchor 2 not found"
    s = s.replace(old_floor, new_floor, 1)
    RULES.write_text(s, encoding="utf-8")
    return True


def patch_segmenter():
    s = SEG.read_text(encoding="utf-8")
    if "import cad_relations" in s and "--no-relations" in s:
        return False

    old = "import cad_rules  # noqa: E402\nfrom cad_rules import TextItem, clean_text, classify_fields, floor_sort_value  # noqa: E402"
    new = "import cad_rules  # noqa: E402\nimport cad_relations  # noqa: E402\nfrom cad_rules import TextItem, clean_text, classify_fields, floor_sort_value  # noqa: E402"
    assert old in s, "seg anchor 1"
    s = s.replace(old, new, 1)

    old_sig = 'def write_report_md(path: Path, meta: Dict[str, Any], sheets_meta: List[Dict[str, Any]]) -> None:'
    new_sig = 'def write_report_md(path: Path, meta: Dict[str, Any], sheets_meta: List[Dict[str, Any]],\n                    relations: Optional[Dict[str, Any]] = None) -> None:'
    assert old_sig in s, "seg anchor 2"
    s = s.replace(old_sig, new_sig, 1)

    old_tail = '''    lines.append("- 本报告由规则引擎自动生成，低置信度图纸请结合原图人工确认后再用于翻模或算量。")
    lines.append("")
    path.write_text("\\n".join(lines), encoding="utf-8")'''
    new_tail = '''    lines.append("- 本报告由规则引擎自动生成，低置信度图纸请结合原图人工确认后再用于翻模或算量。")
    lines.append("")
    if relations:
        by_sheet = {
            int(s["sheet_id"]): {
                "sheet_id": s["sheet_id"],
                "title": s["classification"].get("title") or "",
                "drawing_type": s["classification"].get("drawing_type") or "",
            }
            for s in sheets_meta
        }
        extra = cad_relations.render_markdown(relations, by_sheet=by_sheet)
        if extra:
            lines.extend(extra)
    path.write_text("\\n".join(lines), encoding="utf-8")'''
    assert old_tail in s, "seg anchor 3"
    s = s.replace(old_tail, new_tail, 1)

    old = '''    sheets_meta: List[Dict[str, Any]] = []
    seg_dir = out_dir / "segments"'''
    new = '''    sheets_meta: List[Dict[str, Any]] = []
    rel_payload: List[Dict[str, Any]] = []
    seg_dir = out_dir / "segments"'''
    assert old in s, "seg anchor 4"
    s = s.replace(old, new, 1)

    old = '''            "export_file": export_rel,
            "classification": cls,
        })

    methods = Counter(s["method"] for s in sheets_meta)'''
    new = '''            "export_file": export_rel,
            "classification": cls,
        })
        rel_payload.append({
            "sheet_id": idx,
            "title": cls.get("title") or "",
            "discipline": cls.get("discipline") or "",
            "floor": cls.get("floor") or "",
            "floor_key": cls.get("floor_key") or "",
            "drawing_type": cls.get("drawing_type") or "",
            "drawing_type_code": cls.get("drawing_type_code") or "",
            "element": cls.get("element") or "",
            "drawing_no": cls.get("drawing_no") or "",
            "building": cls.get("building") or "",
            "texts": [{"text": t.text, "x": t.x, "y": t.y} for t in sh.texts],
            "layers": sh.layers[:50],
            "blocks": sh.blocks[:50],
        })

    methods = Counter(s["method"] for s in sheets_meta)'''
    assert old in s, "seg anchor 5"
    s = s.replace(old, new, 1)

    old = '''    result = {"meta": meta, "sheets": sheets_meta}

    # 写文件
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_filename(input_path.stem, 60)
    (out_dir / f"{stem}.result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_catalog_csv(out_dir / f"{stem}.catalog.csv", sheets_meta)
    write_report_md(out_dir / f"{stem}.report.md", meta, sheets_meta)
    # 同时写一份固定名称，方便脚本与 AI 直接读取
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_catalog_csv(out_dir / "catalog.csv", sheets_meta)
    write_report_md(out_dir / "report.md", meta, sheets_meta)
    return result'''
    new = '''    result = {"meta": meta, "sheets": sheets_meta}

    relations: Optional[Dict[str, Any]] = None
    if not getattr(args, "no_relations", False):
        relations = cad_relations.analyze_relations(rel_payload)
        result["relations"] = {
            "summary": relations["summary"],
            "links": relations["links"],
            "missing": relations["missing"],
            "consistency": relations["consistency"],
        }

    # 写文件
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_filename(input_path.stem, 60)
    if relations is not None:
        rel_text = json.dumps(relations, ensure_ascii=False, indent=2)
        (out_dir / f"{stem}.relations.json").write_text(rel_text, encoding="utf-8")
        (out_dir / "relations.json").write_text(rel_text, encoding="utf-8")
    (out_dir / f"{stem}.result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_catalog_csv(out_dir / f"{stem}.catalog.csv", sheets_meta)
    write_report_md(out_dir / f"{stem}.report.md", meta, sheets_meta, relations=relations)
    # 同时写一份固定名称，方便脚本与 AI 直接读取
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_catalog_csv(out_dir / "catalog.csv", sheets_meta)
    write_report_md(out_dir / "report.md", meta, sheets_meta, relations=relations)
    return result'''
    assert old in s, "seg anchor 6"
    s = s.replace(old, new, 1)

    old = '''    p.add_argument("--overrides", default=None, help="人工复核覆写 JSON：按 sheet 顺序给出 correction")
    p.add_argument("--quiet", action="store_true")'''
    new = '''    p.add_argument("--overrides", default=None, help="人工复核覆写 JSON：按 sheet 顺序给出 correction")
    p.add_argument("--no-relations", action="store_true",
                   help="不做跨图关联（系统图/大样图/平面图/剖面图）与剖面↔配筋一致性核对")
    p.add_argument("--quiet", action="store_true")'''
    assert old in s, "seg anchor 7"
    s = s.replace(old, new, 1)

    old = '''                    print(f"    {s['sheet_id']:02d}  {c['discipline']:<4} | {c['floor']:<8} | {c['drawing_type']:<22} | {c['title'] or '—'}  ({c['confidence']}){mark}")'''
    new = '''                    print(f"    {s['sheet_id']:02d}  {c['discipline']:<4} | {c['floor']:<8} | {c['drawing_type']:<22} | {c['title'] or '—'}  ({c['confidence']}){mark}")
                rel_sum = (res.get("relations") or {}).get("summary")
                if rel_sum:
                    cons = rel_sum.get("consistency", {})
                    print(f"    [关联] 链接 {rel_sum.get('link_total', 0)} 条（弱关联 {rel_sum.get('weak_links', 0)}）"
                          f"｜一致性核对：一致 {cons.get('pass', 0)} / 不一致 {cons.get('mismatch', 0)} / 待确认 {cons.get('unverified', 0)}"
                          f"｜缺口提示 {rel_sum.get('missing', 0)} 条")'''
    assert old in s, "seg anchor 8"
    s = s.replace(old, new, 1)
    SEG.write_text(s, encoding="utf-8")
    return True


if __name__ == "__main__":
    a = patch_rules()
    b = patch_segmenter()
    print(f"patched rules={a} segmenter={b}")
    sys.exit(0)
