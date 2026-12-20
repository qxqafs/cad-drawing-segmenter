#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_skill_zip.py — 生成可直接上传/安装的压缩包（v2.3.0）

产物：
  dist/cad-drawing-segmenter.zip            单 Skill（给 Claude.ai Skills 等单技能上传）
  dist/cad-building-modeler.zip             单 Skill（建筑建模与广联达桥接）
  dist/cad-drawing-segmenter-plugin-v2.3.0.zip  完整插件包（.claude-plugin + 两个 skills + mcp + docs + tests）

说明：单 Skill zip 顶层目录必须是技能名（内含 SKILL.md）；完整插件包顶层为
cad-drawing-segmenter-plugin/，解压后可用于 claude --plugin-dir 或手动复制 skills。

用法：
  python3 scripts/build_skill_zip.py
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_ROOT = ROOT / "skills"
DIST = ROOT / "dist"


def _skip(p: Path) -> bool:
    return "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo", ".DS_Store")


def build_skill_zip(skill_name: str) -> tuple[Path, int]:
    skill_dir = SKILLS_ROOT / skill_name
    out = DIST / f"{skill_name}.zip"
    count = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(skill_dir.rglob("*")):
            if not p.is_file() or _skip(p):
                continue
            zf.write(p, arcname=str(Path(skill_name) / p.relative_to(skill_dir)))
            count += 1
    return out, count


def build_plugin_zip(version: str) -> tuple[Path, int]:
    out = DIST / f"cad-drawing-segmenter-plugin-v{version}.zip"
    include_dirs = [".claude-plugin", "skills", "mcp", "adapters", "docs", "scripts", "tests"]
    include_files = ["README.md", "requirements.txt", "LICENSE"]
    count = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in include_files:
            p = ROOT / name
            if p.is_file():
                zf.write(p, arcname=f"cad-drawing-segmenter-plugin/{name}")
                count += 1
        for d in include_dirs:
            base = ROOT / d
            if not base.exists():
                continue
            for p in sorted(base.rglob("*")):
                if not p.is_file() or _skip(p):
                    continue
                zf.write(p, arcname=str(Path("cad-drawing-segmenter-plugin") / p.relative_to(ROOT)))
                count += 1
    return out, count


def main() -> int:
    DIST.mkdir(parents=True, exist_ok=True)
    for d in sorted(SKILLS_ROOT.iterdir()):
        if d.is_dir() and (d / "SKILL.md").exists():
            out, n = build_skill_zip(d.name)
            print(f"已生成 {out}（{n} 个文件，{out.stat().st_size/1024:.1f} KB）")
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    out, n = build_plugin_zip(plugin["version"])
    print(f"已生成 {out}（{n} 个文件，{out.stat().st_size/1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())