#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.5.0 识图知识库桥接（SQLite + Wiki → model_spec → 模型）回归测试。

覆盖：
  - WorkBuddy「CAD 图纸知识库」式输出（SQLite 构件表 + Markdown Wiki）自动探查导入；
  - 表内 mm→m 换算、JSON geometry 解析、楼层表读取、缺省柱高/墙高按楼层高；
  - 未映射类别与缺几何行不编造，进入待补全记录；
  - handoff JSON 透传模式；
  - 生成的 knowledge_spec 可直接建模并输出 GTJ/GQI 桥接包、IFC 与报告中的知识库来源块。
"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "cad-building-modeler" / "scripts"
if str(SKILL) not in sys.path:
    sys.path.insert(0, str(SKILL))

from make_kb_bridge_demo import build_kb_source  # noqa: E402
from kb_bridge import ingest_handoff, ingest_sqlite  # noqa: E402
from model_builder import build_model_from_spec  # noqa: E402
from model_schema import validate_model  # noqa: E402


class TestKBBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_kb_bridge_test_")
        cls.base = Path(cls.tmp.name)
        cls.src = build_kb_source(cls.base)
        cls.db = cls.src / "cad_knowledge.sqlite"
        cls.wiki = sorted((cls.src / "wiki").glob("*.md"))
        cls.out = cls.base / "kb_import"
        cls.res = ingest_sqlite(cls.db, cls.wiki, cls.out, project="知识库桥接测试")
        cls.spec = cls.res["spec"]
        cls.digest = cls.res["digest"]
        cls.by_name = {}
        for e in cls.spec["elements"]:
            cls.by_name.setdefault(e["name"], []).append(e)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_01_sqlite_wiki_summary(self):
        s = self.digest["summary"]
        self.assertEqual(s["candidate_rows"], 13)
        self.assertEqual(s["mapped_elements"], 11)
        self.assertEqual(s["unresolved_rows"], 2)
        self.assertEqual(self.digest["candidate_tables"], ["elements"])
        self.assertEqual(len(self.digest["wiki_files"]), 1)
        self.assertEqual(self.digest["wiki_files"][0]["file"], "结构说明.md")
        self.assertIn("一层结构施工图说明", self.digest["wiki_files"][0]["headings"])
        self.assertTrue((self.out / "knowledge_spec.json").exists())
        self.assertTrue((self.out / "comprehension.md").exists())
        self.assertTrue((self.out / "kb_digest.json").exists())
        self.assertTrue((self.out / "elements.json").exists())

    def test_02_units_geometry_and_storeys(self):
        st = {s["id"]: s for s in self.spec["storeys"]}
        self.assertEqual(st["F1"]["elevation"], 0.0)
        self.assertEqual(st["F1"]["height"], 4.2)
        self.assertEqual(st["F2"]["elevation"], 4.2)
        self.assertEqual(st["F2"]["height"], 3.6)
        self.assertEqual(st["F1"]["name"], "1层")
        # 框架柱：mm → m
        g = self.by_name["KZ1"][0]["geometry"]
        self.assertAlmostEqual(g["x"], 6.0); self.assertAlmostEqual(g["y"], 3.0)
        self.assertAlmostEqual(g["width"], 0.6); self.assertAlmostEqual(g["height"], 4.2)
        # 构造柱未给高度 → 按所在楼层高 4.2m
        self.assertAlmostEqual(self.by_name["GZ1"][0]["geometry"]["height"], 4.2)
        # 梁：300×700 mm + 端点 6000mm，同表 z 标高 3.5m 不误缩放
        g = self.by_name["KL1"][0]["geometry"]
        self.assertAlmostEqual(g["x2"], 6.0); self.assertAlmostEqual(g["width"], 0.3)
        self.assertAlmostEqual(g["height"], 0.7); self.assertAlmostEqual(g["z1"], 3.5)
        # 板：几何来自 attributes JSON（mm → m）
        g = self.by_name["LB1"][0]["geometry"]
        self.assertAlmostEqual(g["width"], 6.0); self.assertAlmostEqual(g["depth"], 5.0)
        self.assertAlmostEqual(g["thickness"], 0.12)
        # 墙：厚度 200mm，墙高按 F1 4.2m
        g = self.by_name["MQ1"][0]["geometry"]
        self.assertAlmostEqual(g["thickness"], 0.2); self.assertAlmostEqual(g["height"], 4.2)
        self.assertAlmostEqual(g["z2"], 4.2)
        # 给水管：立管 z2=4.0m 不被 mm 缩放；DN100 保留毫米
        g = self.by_name["JL-1"][0]["geometry"]
        self.assertAlmostEqual(g["z2"], 4.0); self.assertEqual(g["diameter_mm"], 100.0)
        # 风管：1000×400 mm
        g = self.by_name["KT-F1"][0]["geometry"]
        self.assertEqual(g["width_mm"], 1000.0); self.assertEqual(g["height_mm"], 400.0)
        # 门窗
        self.assertAlmostEqual(self.by_name["C1518"][0]["geometry"]["width"], 1.5)
        self.assertAlmostEqual(self.by_name["M1021"][0]["geometry"]["height"], 2.1)

    def test_03_unresolved_not_fabricated(self):
        self.assertNotIn("XX1", self.by_name)
        self.assertNotIn("KZ3", self.by_name)
        reasons = {u["name"]: u["reason"] for u in self.digest["unresolved_samples"]}
        self.assertEqual(reasons["XX1"], "unmapped_category")
        self.assertEqual(reasons["KZ3"], "missing_section")
        comp = (self.out / "comprehension.md").read_text(encoding="utf-8")
        self.assertIn("待补全 / 未拦截记录", comp)
        self.assertIn("不编造几何", comp)
        self.assertIn("Markdown Wiki 索引", comp)
        self.assertTrue(any("未进入模型" in w for w in self.digest["warnings"]))

    def test_04_rerun_is_deterministic(self):
        out2 = self.base / "kb_import_2"
        res2 = ingest_sqlite(self.db, self.wiki, out2, project="知识库桥接测试")
        self.assertEqual(res2["spec"]["elements"], self.spec["elements"])
        self.assertEqual(res2["digest"]["summary"], self.digest["summary"])
        self.assertEqual((self.out / "comprehension.md").read_text(encoding="utf-8"),
                         (out2 / "comprehension.md").read_text(encoding="utf-8"))

    def test_05_handoff_json_passthrough(self):
        out = self.base / "handoff_import"
        res = ingest_handoff(self.out / "knowledge_spec.json", out, project="handoff测试")
        m = validate_model(res["spec"])
        self.assertEqual(len(m["elements"]), 11)
        self.assertEqual(res["spec"]["meta"]["project"], "handoff测试")
        self.assertEqual(res["spec"]["meta"]["knowledge_base"]["source_type"], "handoff_json")
        self.assertTrue((out / "knowledge_spec.json").exists())

    def test_06_empty_schema_warns(self):
        db = self.base / "empty_kb.sqlite"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE drawings(id INTEGER PRIMARY KEY, name TEXT, note TEXT)")
        conn.execute("INSERT INTO drawings(name,note) VALUES ('A-01','仅图纸目录，无构件表')")
        conn.commit(); conn.close()
        res = ingest_sqlite(db, [], self.base / "empty_out")
        self.assertEqual(res["digest"]["summary"]["mapped_elements"], 0)
        self.assertTrue(any("未映射到任何可建模构件" in w for w in res["digest"]["warnings"]))

    def test_07_model_builder_from_kb_spec(self):
        out = self.base / "model_out"
        res = build_model_from_spec(self.spec, str(out), make_preview=False, strict_ifc=False)
        model = res["model"]
        self.assertEqual(len(model["elements"]), 11)
        self.assertEqual(model["meta"]["knowledge_base"]["mapped_elements"], 11)
        self.assertTrue(res["glodon_audit"]["ok"], res["glodon_audit"]["failures"])
        self.assertTrue((out / "building_model.ifc").exists())
        self.assertEqual(len(res["revit_manifest"]["ifc_check"].get("validation_errors", [])), 0)
        report = (out / "report.md").read_text(encoding="utf-8")
        self.assertIn("### 识图知识库桥接（CAD Knowledge Base → model_spec）", report)
        self.assertIn("待补全 2 行", report)
        self.assertIn("识别数量不等于工程量", report)
        g = json.loads((out / "glodon/glodon_bridge.json").read_text(encoding="utf-8"))
        self.assertIn("GTJ-F1.dxf", g["files"]["gtj_cad_files"])
        self.assertIn("GTJ-F2.dxf", g["files"]["gtj_cad_files"])
        self.assertIn("GQI-F1-给排水.dxf", g["files"]["gqi_cad_files"])


if __name__ == "__main__":
    unittest.main(verbosity=2)