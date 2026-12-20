#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dwg_convert.py — DWG → DXF 转换辅助（依赖本机已安装的免费转换器）

支持（按优先级自动探测）：
  1. ODA File Converter（免费，Windows/macOS/Linux 均有安装包）
     下载：https://www.opendesign.com/guestfiles/oda_file_converter
  2. LibreDWG 的 dwg2dxf 命令行
  3. 环境变量 ODA_FILE_CONVERTER 指定转换器可执行文件路径

用法：
  python dwg_convert.py --check
  python dwg_convert.py --input drawing.dwg --out ./converted
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional


def _candidates() -> list:
    cands = []
    env = os.environ.get("ODA_FILE_CONVERTER")
    if env:
        cands.append(env)
    for name in ("ODAFileConverter", "oda_file_converter", "TeighaFileConverter", "dwg2dxf"):
        p = shutil.which(name)
        if p:
            cands.append(p)
    # 常见安装路径
    patterns = [
        r"C:\Program Files\ODA\ODAFileConverter*\ODAFileConverter.exe",
        r"C:\Program Files (x86)\ODA\ODAFileConverter*\ODAFileConverter.exe",
        "/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter",
        "/usr/bin/ODAFileConverter",
        "/usr/local/bin/ODAFileConverter",
        "/opt/ODAFileConverter/ODAFileConverter",
        "/snap/bin/oda-file-converter",
    ]
    for pat in patterns:
        cands.extend(sorted(glob.glob(pat)))
    return list(dict.fromkeys(cands))


def find_converter() -> Optional[str]:
    for c in _candidates():
        if os.path.exists(c) or shutil.which(c):
            return c
    return None


def convert_dwg_to_dxf(dwg_path: Path, out_dir: Path) -> Optional[Path]:
    """把单个 DWG 转为 DXF，返回 DXF 路径；找不到转换器时返回 None。"""
    dwg_path = Path(dwg_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 已存在转换结果则直接复用
    existing = out_dir / (dwg_path.stem + ".dxf")
    if existing.exists() and existing.stat().st_mtime >= dwg_path.stat().st_mtime:
        return existing

    conv = find_converter()
    if not conv:
        return None
    base = os.path.basename(conv).lower()

    if "dwg2dxf" in base:
        cmd = [conv, "-o", str(existing), str(dwg_path)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and existing.exists():
            return existing
        raise RuntimeError(f"dwg2dxf 失败: {r.stderr.strip()[:300]}")

    # ODA File Converter 只接受“文件夹→文件夹”的批量转换
    with tempfile.TemporaryDirectory(prefix="oda_in_") as tmp_in:
        tmp_in_path = Path(tmp_in)
        shutil.copy2(dwg_path, tmp_in_path / dwg_path.name)
        cmd = [conv, str(tmp_in_path), str(out_dir), "ACAD2018", "DXF", "0", "1", "*.DWG"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if existing.exists():
            return existing
        # 某些版本会输出大小写不同的文件名
        for cand in out_dir.glob(dwg_path.stem + ".*"):
            if cand.suffix.lower() == ".dxf":
                return cand
        raise RuntimeError(f"ODA File Converter 未生成 DXF（返回码 {r.returncode}）: {r.stderr.strip()[:300]}")


def main() -> int:
    ap = argparse.ArgumentParser(description="DWG → DXF 转换")
    ap.add_argument("--input", "-i", help="DWG 文件或目录（--check 时可省略）")
    ap.add_argument("--out", "-o", default="./converted", help="输出目录")
    ap.add_argument("--check", action="store_true", help="只检查本机是否有可用转换器")
    args = ap.parse_args()

    conv = find_converter()
    print(f"转换器: {conv or '未找到'}")
    if args.check:
        return 0 if conv else 1
    if not args.input:
        ap.error("需要 --input 指定 DWG 文件或目录（或使用 --check 仅检查转换器）")
    if not conv:
        print("未找到 DWG→DXF 转换器。请安装 ODA File Converter（免费）或 LibreDWG，"
              "也可以在 AutoCAD/中望CAD/浩辰CAD 中“另存为 DXF”。", file=sys.stderr)
        return 1
    inp = Path(args.input)
    files = [inp] if inp.is_file() else sorted(inp.glob("*.dwg")) + sorted(inp.glob("*.DWG"))
    out = Path(args.out)
    for f in files:
        try:
            p = convert_dwg_to_dxf(f, out)
            print(f"[√] {f.name} → {p}")
        except Exception as ex:
            print(f"[×] {f.name}: {ex}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
