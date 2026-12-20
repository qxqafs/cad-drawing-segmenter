#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_kb_bridge_demo.py — 生成“CAD 识图知识库 → cad-building-modeler”桥接演示数据（v2.6.0）

说明：演示数据是**合成的 SQLite + Markdown Wiki**，用来验证桥接接口与单位换算，
不代表任何真实工程图纸或 WorkBuddy 技能包的内部表结构；真实知识库由外部 CAD 识图技能生成后，
通过 `kb_bridge.py` 自动探查表/列并导入。

用法：
  python3 make_kb_bridge_demo.py --out /tmp/kb_bridge_demo
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from kb_bridge import ingest_sqlite  # noqa: E402

ELEMENTS = [
    # category, name, storey, sheet, layer, x, y, z, w, d, h, t, x1, y1, x2, y2, z1, z2, dia, raw_text
    ("框架柱", "KZ1", "F1", "一层柱平法施工图", "GTJ-柱", 6000, 3000, 0, 600, 600, 4200, None, None, None, None, None, None, None, None, "KZ1 600×600 4C25 C8@100/200(2) @A1"),
    ("构造柱", "GZ1", "F1", "一层柱平法施工图", "GTJ-柱", 12000, 3000, 0, 200, 200, None, None, None, None, None, None, None, None, None, "GZ1 200×200 4C14 C6@200 @B1"),
    ("框架柱", "KZ2", "F2", "二层柱平法施工图", "GTJ-柱", 6000, 3000, 4200, 600, 600, 3600, None, None, None, None, None, None, None, None, "KZ2 600×600 4C25 C8@100/200(2) @A1"),
    ("框架梁", "KL1", "F1", "一层梁平法施工图", "GTJ-梁", None, None, None, None, None, None, None, 0, 0, 6000, 0, 3500, 3500, None, "KL1(1) 300×700 C8@100/200(2) 4C25;6C25"),
    ("现浇板", "LB1", "F1", "一层板平法施工图", "GTJ-板", None, None, None, None, None, None, None, None, None, None, None, None, None, None, "LB1 h=120 C8@150 @A1-B2"),
    ("砌体墙", "MQ1", "F1", "一层建筑平面图", "A-墙", None, None, None, None, None, None, None, 0, 0, 5000, 0, 0, None, None, "MQ1 200 砌体墙 @A1-A2"),
    ("窗", "C1518", "F1", "一层建筑平面图", "A-门窗", 3000, 0, 900, 1500, None, 1500, None, None, None, None, None, None, None, None, "C1518 1500×1500 @A1"),
    ("门", "M1021", "F1", "一层建筑平面图", "A-门窗", 2000, 0, 0, 1000, None, 2100, None, None, None, None, None, None, None, None, "M1021 1000×2100 @A1"),
    ("给水管道", "JL-1", "F1", "一层给水平面图", "GQI-给水", None, None, None, None, None, None, None, 0, 0, 3000, 0, 0, 4.0, 100, "JL-1 DN100"),
    ("通风风管", "KT-F1", "F1", "一层通风平面图", "GQI-通风", None, None, None, None, None, None, None, 0, 3000, 4000, 3000, 3.2, 3.2, None, "KT-F1 1000×400"),
    ("配电箱", "ZJF1", "F1", "一层强电平面图", "GQI-设备", 1000, 1000, 1.4, 800, 300, 1200, None, None, None, None, None, None, None, None, "ZJF1 800×300×1200"),
    ("幕墙", "XX1", "F1", "一层建筑平面图", "A-幕墙", 0, 0, 0, 1000, 1000, 3000, None, None, None, None, None, None, None, None, "XX1 幕墙（类别未映射测试）"),
    ("框架柱", "KZ3", "F2", "二层柱平法施工图", "GTJ-柱", 12000, 3000, 4200, None, None, 3600, None, None, None, None, None, None, None, None, "KZ3（缺截面尺寸测试）"),
]

WIKI_MD = """# 一层结构施工图说明

## 混凝土强度与钢筋
- 柱混凝土强度等级 C30，梁板 C30；钢筋 HRB400（C）。
- 梁 KL1 截面 300×700，板 LB1 厚 120mm。

## 建模注意
- 本 Wiki 用于人工/大模型检索说明，不直接生成构件；构件几何以 SQLite 表中显式字段为准。
- 识别数量不等于工程量，楼层标高与层高应回查结构楼层表。
"""


def build_kb_source(out_dir: Path) -> Path:
    """生成 kb_source/{cad_knowledge.sqlite,wiki/结构说明.md}，返回 kb_source 目录。"""
    src = out_dir / "kb_source"
    (src / "wiki").mkdir(parents=True, exist_ok=True)
    db = src / "cad_knowledge.sqlite"
    if db.exists():
        db.unlink()
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE elements(
        id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, name TEXT, storey TEXT, sheet TEXT, layer TEXT,
        x REAL, y REAL, z REAL, width REAL, depth REAL, height REAL, thickness REAL,
        x1 REAL, y1 REAL, x2 REAL, y2 REAL, z1 REAL, z2 REAL, diameter REAL,
        raw_text TEXT, attributes TEXT)""")
    conn.execute("CREATE TABLE storeys(id TEXT PRIMARY KEY, name TEXT, elevation REAL, height REAL)")
    conn.executemany("INSERT INTO storeys(id,name,elevation,height) VALUES (?,?,?,?)", [
        ("F1", "1层", 0.0, 4.2), ("F2", "2层", 4.2, 3.6),
    ])
    conn.execute("CREATE TABLE sheets(id INTEGER PRIMARY KEY, sheet_name TEXT, discipline TEXT, storey TEXT)")
    conn.executemany("INSERT INTO sheets(sheet_name,discipline,storey) VALUES (?,?,?)", [
        ("一层柱平法施工图", "结构", "F1"), ("一层梁平法施工图", "结构", "F1"),
        ("一层板平法施工图", "结构", "F1"), ("一层建筑平面图", "建筑", "F1"),
        ("一层给水平面图", "给排水", "F1"), ("二层柱平法施工图", "结构", "F2"),
    ])
    cols = ["category", "name", "storey", "sheet", "layer", "x", "y", "z", "width", "depth", "height", "thickness",
            "x1", "y1", "x2", "y2", "z1", "z2", "diameter", "raw_text"]
    for row in ELEMENTS:
        attrs = None
        if row[1] == "LB1":
            # 演示 geometry 存储在 JSON 属性列（不依赖直接几何列）
            attrs = json.dumps({"geometry": {"x": 0, "y": 0, "width": 6000, "depth": 5000, "thickness": 120}}, ensure_ascii=False)
            row = row[:5] + (None,) * 14 + (row[-1],)
        conn.execute(f"INSERT INTO elements({','.join(cols)},attributes) VALUES ({','.join(['?'] * (len(cols) + 1))})",
                     tuple(row) + (attrs,))
    conn.commit()
    conn.close()
    (src / "wiki" / "结构说明.md").write_text(WIKI_MD, encoding="utf-8")
    return src


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成 CAD 识图知识库桥接演示（合成 SQLite + Wiki）")
    ap.add_argument("--out", "-o", default="./kb_bridge_demo")
    args = ap.parse_args(argv)
    out = Path(args.out)
    src = build_kb_source(out)
    db = src / "cad_knowledge.sqlite"
    wiki = sorted((src / "wiki").glob("*.md"))
    res = ingest_sqlite(db, wiki, out / "kb_import", project="CAD 识图知识库桥接演示（合成数据）")
    s = res["digest"]["summary"]
    print(f"已生成知识库桥接演示：{out}（候选 {s['candidate_rows']} 行 → 构件 {s['mapped_elements']} 个，待补全 {s['unresolved_rows']} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())