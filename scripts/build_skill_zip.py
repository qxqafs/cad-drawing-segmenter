#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_skill_zip.py — 打成可上传到 Claude.ai / Claude Desktop「Skills」的 zip 包

产物：dist/cad-drawing-segmenter.zip
压缩包内顶层目录为 cad-drawing-segmenter/（含 SKILL.md、references、scripts、assets、examples），
不含 __pycache__ / *.pyc / tests 等仓库辅助文件。

用法：
  python3 scripts/build_skill_zip.py
"""
from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "cad-drawing-segmenter"
OUT = ROOT / "dist" / "cad-drawing-segmenter.zip"


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(SKILL_DIR.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT / "skills")
            if "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
                continue
            zf.write(p, arcname=str(Path("cad-drawing-segmenter") / p.relative_to(SKILL_DIR)))
            count += 1
    print(f"已生成 {OUT}（{count} 个文件，{OUT.stat().st_size/1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
