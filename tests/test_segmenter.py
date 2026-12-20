#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test_segmenter.py — 端到端自测（无需 pytest，直接 python3 tests/test_segmenter.py）

覆盖：
  1. 规则引擎：楼层/图种/专业判定（含结构剖面图、系统图通用楼层）
  2. 演示 DXF（带图框 + 图框块）：7 张图纸分类正确、逐张 DXF 导出且内容隔离
  3. 无图框 DXF：空白网格聚类兜底
  4. 布局(Paper Space)出图：按布局识别且不把模型底稿误当图纸
  5. overrides.json 人工覆写
  6. 跨图关联演示 DXF（10 张）：系统图↔平面图、大样图↔平面图、剖切索引↔剖面图、
     剖面图↔配筋图一致性（一致 / 不一致）、MCP link_cad_sheets
  7. MCP stdio 握手 + 工具调用
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "cad-drawing-segmenter" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import cad_rules  # noqa: E402
import make_demo_dxf  # noqa: E402
import make_demo_relations_dxf  # noqa: E402
import cad_segmenter  # noqa: E402


class TestRules(unittest.TestCase):
    def test_floor_parsing(self):
        cases = {
            "一层梁配筋图": ("1层", "1"),
            "二层板配筋图": ("2层", "2"),
            "地下一层墙柱平法施工图": ("地下1层", "-1"),
            "2~11层剪力墙平法施工图": ("2~11层", "2"),
            "屋面梁板配筋图": ("屋面层", "屋面层"),
            "3#楼一层平面图": ("1层", "1"),
            "标准层结构平面图": ("标准层", "标准层"),
        }
        for text, (display, key) in cases.items():
            r = cad_rules.classify_text(text + " 结施-01 专业：结构")
            self.assertEqual(r["floor"], display, msg=f"{text} -> {r['floor']}")
            self.assertEqual(r["floor_key"], key, msg=text)

    def test_type_and_discipline(self):
        r = cad_rules.classify_text("一层梁配筋图 图号：结施-05 专业：结构 KL1(2) 300×600 Φ8@100/200(2)")
        self.assertEqual((r["discipline"], r["drawing_type_code"], r["element"]), ("结构", "struct_beam_plan", "梁"))
        r = cad_rules.classify_text("二层板配筋图 图号：结施-12 专业：结构 LB1 h=120 Φ8@150")
        self.assertEqual((r["drawing_type_code"], r["element"]), ("struct_slab_plan", "板"))
        r = cad_rules.classify_text("屋顶平面图 建施-10 1:100 坡度2%")
        self.assertEqual((r["discipline"], r["floor"], r["drawing_type_code"]), ("建筑", "屋面层", "arch_roof_plan"))
        r = cad_rules.classify_text("结构设计总说明 结施-01")
        self.assertEqual((r["discipline"], r["floor_key"]), ("结构", "通用"))
        r = cad_rules.classify_text("一层给水平面图 水施-04")
        self.assertEqual((r["discipline"], r["floor"]), ("给排水", "1层"))

    def test_section_and_system(self):
        r = cad_rules.classify_text("一层1-1剖面图 图号：结施-06 专业：结构")
        self.assertEqual((r["discipline"], r["drawing_type_code"], r["floor"]),
                         ("结构", "struct_section", "1层"))
        r = cad_rules.classify_text("给水系统图 图号：水施-01 专业：给排水 WL-1 PL-1")
        self.assertEqual((r["discipline"], r["floor_key"], r["drawing_type"]), ("给排水", "通用", "给水系统图"))
        r = cad_rules.classify_text("配电系统图 图号：电施-01 专业：电气 AL1 AP1")
        self.assertEqual((r["discipline"], r["floor_key"]), ("电气", "通用"))

    def test_no_false_floor_from_building_no(self):
        mentions = cad_rules.parse_floor_mentions("3#楼 一层平面图")
        self.assertEqual([m.display for m in mentions], ["1层"])


class TestDemoDxf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cadseg_test_")
        cls.tmpdir = Path(cls.tmp.name)
        cls.demo = make_demo_dxf.build_demo(cls.tmpdir / "demo_project.dxf", frames=True)
        cls.out = cls.tmpdir / "out"
        rc = cad_segmenter.main(["--input", str(cls.demo), "--out", str(cls.out), "--quiet"])
        assert rc == 0
        cls.result = json.loads((cls.out / "result.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sheet_count_and_classification(self):
        sheets = self.result["sheets"]
        self.assertEqual(len(sheets), 7)
        got = [(s["classification"]["discipline"], s["classification"]["floor"],
                s["classification"]["drawing_type_code"]) for s in sheets]
        expected = [
            ("建筑", "1层", "arch_floor_plan"),
            ("结构", "1层", "struct_beam_plan"),
            ("结构", "2层", "struct_slab_plan"),
            ("结构", "2层", "struct_column_plan"),
            ("结构", "通用（不区分楼层）", "struct_general_notes"),
            ("结构", "屋面层", "struct_beam_slab_plan"),
            ("结构", "地下1层", "struct_wall_column_plan"),
        ]
        self.assertEqual(got, expected)
        self.assertTrue(all(not s["classification"]["needs_review"] for s in sheets))
        self.assertTrue(all(s["classification"]["reasoning"] for s in sheets))

    def test_exported_dxf_isolated(self):
        import ezdxf
        segs = sorted((self.out / "segments").glob("*.dxf"))
        self.assertEqual(len(segs), 7)
        text_by_file = {}
        for f in segs:
            d = ezdxf.readfile(str(f))
            texts = []
            for e in d.modelspace():
                if e.dxftype() == "TEXT":
                    texts.append(e.dxf.text)
                elif e.dxftype() == "MTEXT":
                    texts.append(e.plain_text())
                elif e.dxftype() == "INSERT":
                    texts.extend(a.dxf.text for a in e.attribs)
            text_by_file[f.name] = " ".join(texts)
        beam = next(k for k in text_by_file if "梁配筋图" in k and "1层" in k)
        slab = next(k for k in text_by_file if "板配筋图" in k)
        self.assertIn("KL1(2) 300×600", text_by_file[beam])
        self.assertNotIn("LB1 h=120", text_by_file[beam])
        self.assertIn("LB1 h=120", text_by_file[slab])
        self.assertNotIn("KL1(2) 300×600", text_by_file[slab])
        self.assertTrue((self.out / "catalog.csv").exists())
        self.assertTrue((self.out / "report.md").exists())
        # 旧演示图没有系统图/大样/剖面，关联结果应为空但文件仍生成
        self.assertTrue((self.out / "relations.json").exists())
        rel = json.loads((self.out / "relations.json").read_text(encoding="utf-8"))
        self.assertEqual(rel["summary"]["link_total"], 0)
        self.assertEqual(rel["summary"]["consistency"]["total"], 0)

    def test_report_contains_reasoning(self):
        md = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("思考链", md)
        self.assertIn("一层梁配筋图", md)
        self.assertIn("置信度", md)


class TestRelations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cadrel_test_")
        cls.tmpdir = Path(cls.tmp.name)
        cls.demo = make_demo_relations_dxf.build_relations_demo(cls.tmpdir / "demo_relations.dxf")
        cls.out = cls.tmpdir / "out"
        rc = cad_segmenter.main(["--input", str(cls.demo), "--out", str(cls.out), "--quiet"])
        assert rc == 0
        cls.result = json.loads((cls.out / "result.json").read_text(encoding="utf-8"))
        cls.rel = json.loads((cls.out / "relations.json").read_text(encoding="utf-8"))
        cls.report = (cls.out / "report.md").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _by_title(self, part):
        return next(s for s in self.result["sheets"] if part in s["classification"]["title"])

    def test_demo_classification(self):
        self.assertEqual(len(self.result["sheets"]), 10)
        codes = {s["classification"]["title"]: (s["classification"]["discipline"],
                                                s["classification"]["drawing_type_code"],
                                                s["classification"]["floor_key"])
                 for s in self.result["sheets"]}
        self.assertEqual(codes["一层1-1剖面图"], ("结构", "struct_section", "1"))
        self.assertEqual(codes["一层2-2剖面图"], ("结构", "struct_section", "1"))
        self.assertEqual(codes["给水系统图"], ("给排水", "plumb_dynamic", "通用"))
        self.assertEqual(codes["配电系统图"], ("电气", "elec_dynamic", "通用"))
        self.assertTrue(all(not s["classification"]["needs_review"] for s in self.result["sheets"]))

    def _links(self, etype):
        return [l for l in self.rel["links"] if l["type"] == etype]

    def test_system_plan_links(self):
        sp = self._links("system_plan")
        self.assertEqual(len(sp), 2)
        water = next(l for l in sp if l["from_title"] == "给水系统图")
        self.assertEqual(water["to_title"], "一层给排水平面图")
        self.assertEqual(water["status"], "linked")
        self.assertEqual(sorted(water["keys"]), ["PL1", "WL1", "WL2"])
        self.assertGreaterEqual(water["confidence"], 0.9)
        elec = next(l for l in sp if l["from_title"] == "配电系统图")
        self.assertEqual(elec["to_title"], "一层照明平面图")
        self.assertEqual(sorted(elec["keys"]), ["AL1", "AL2"])

    def test_detail_and_drawing_ref_links(self):
        refs = self._links("drawing_ref")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["from_title"], "一层平面图")
        self.assertEqual(refs[0]["to_title"], "一层卫生间大样图")
        self.assertEqual(refs[0]["keys"], ["建施-20"])
        kw = self._links("detail_keyword")
        pairs = {(l["from_title"], l["to_title"]): l for l in kw}
        self.assertIn(("一层楼梯大样图", "一层平面图"), pairs)
        self.assertEqual(pairs[("一层楼梯大样图", "一层平面图")]["keys"], ["楼梯"])
        self.assertIn(("一层卫生间大样图", "一层给排水平面图"), pairs)

    def test_section_cut_links(self):
        sc = self._links("section_cut")
        pairs = {(l["from_title"], l["to_title"], l["keys"][0]) for l in sc}
        self.assertIn(("一层梁配筋图", "一层1-1剖面图", "1-1"), pairs)
        self.assertIn(("一层梁配筋图", "一层2-2剖面图", "2-2"), pairs)
        self.assertIn(("一层平面图", "一层1-1剖面图", "1-1"), pairs)
        self.assertEqual(len(sc), 4)
        self.assertTrue(all(l["status"] == "linked" for l in sc))

    def test_section_vs_rebar_consistency(self):
        checks = self.rel["consistency"]
        self.assertEqual(len(checks), 3)
        by_key = {(c["section_title"], c["beam"]): c for c in checks}
        ok1 = by_key[("一层1-1剖面图", "KL1")]
        self.assertEqual(ok1["status"], "pass")
        self.assertEqual(ok1["plan_title"], "一层梁配筋图")
        self.assertEqual([it["item"] for it in ok1["items"]], ["截面尺寸", "箍筋", "上部纵筋", "下部纵筋"])
        self.assertTrue(all(it["ok"] is True for it in ok1["items"]))
        ok2 = by_key[("一层1-1剖面图", "WKL2")]
        self.assertEqual(ok2["status"], "pass")
        bad = by_key[("一层2-2剖面图", "KL1")]
        self.assertEqual(bad["status"], "mismatch")
        item = next(it for it in bad["items"] if it["item"] == "下部纵筋")
        self.assertFalse(item["ok"])
        self.assertEqual((item["section"], item["plan"]), ("5Φ22", "4Φ25"))
        summary = self.rel["summary"]["consistency"]
        self.assertEqual((summary["pass"], summary["mismatch"], summary["unverified"]), (2, 1, 0))

    def test_report_and_result_embed(self):
        self.assertIn("## 五、跨图关联关系", self.report)
        self.assertIn("## 六、剖面图 ↔ 配筋图 一致性核对", self.report)
        self.assertIn("❌ 不一致", self.report)
        self.assertIn("5Φ22", self.report)
        self.assertEqual(self.result["relations"]["summary"]["link_total"], 9)
        self.assertTrue((self.out / "demo_relations.relations.json").exists())

    def test_no_relations_flag(self):
        out = self.tmpdir / "out_norel"
        rc = cad_segmenter.main(["--input", str(self.demo), "--out", str(out), "--quiet", "--no-relations"])
        self.assertEqual(rc, 0)
        self.assertFalse((out / "relations.json").exists())
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertNotIn("relations", res)

    def test_mcp_link_tool(self):
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "mcp" / "server.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        def send(obj):
            proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()
        r = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertIn("link_cad_sheets", [t["name"] for t in r["result"]["tools"]])
        r = send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "link_cad_sheets", "arguments": {"input_path": str(self.demo)}}})
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertEqual(payload["summary"]["link_total"], 9)
        self.assertEqual(payload["summary"]["consistency"]["mismatch"], 1)
        self.assertEqual(len(payload["links"]), 9)
        proc.stdin.close()
        proc.wait(timeout=10)
        self.assertEqual(proc.returncode, 0)


class TestGridFallback(unittest.TestCase):
    def test_no_frames_grid_cluster(self):
        with tempfile.TemporaryDirectory() as td:
            p = make_demo_dxf.build_demo(Path(td) / "demo_no_frames.dxf", frames=False)
            out = Path(td) / "out"
            rc = cad_segmenter.main(["--input", str(p), "--out", str(out), "--quiet"])
            self.assertEqual(rc, 0)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(len(res["sheets"]), 7)
            self.assertTrue(all(s["method"] == "grid_cluster" for s in res["sheets"]))
            self.assertTrue(all(not s["classification"]["needs_review"] for s in res["sheets"]))
            self.assertEqual(res["sheets"][1]["classification"]["drawing_type_code"], "struct_beam_plan")


class TestPaperSpace(unittest.TestCase):
    def test_paperspace_layout(self):
        import ezdxf
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            doc = ezdxf.new("R2010")
            doc.header["$INSUNITS"] = 4
            msp = doc.modelspace()
            for i in range(5):
                msp.add_line((i * 5000, 0), (i * 5000, 20000))
                msp.add_line((0, i * 4000), (25000, i * 4000))
            msp.add_text("KZ1 400x400 4Φ25 Φ8@100/200", height=500).set_placement((2000, 15000))
            ps = doc.layouts.get("Layout1")
            ps.add_lwpolyline([(0, 0), (841, 0), (841, 594), (0, 594)], close=True)
            ps.add_text("图名：三层柱平法施工图", height=5).set_placement((560, 60))
            ps.add_text("图号：结施-18", height=5).set_placement((560, 40))
            ps.add_text("专业：结构", height=5).set_placement((560, 20))
            ps.add_viewport(center=(420, 300), size=(700, 450),
                            view_center_point=(12000, 10000), view_height=25000)
            f = td / "ps.dxf"
            doc.saveas(str(f))
            out = td / "out"
            cad_segmenter.main(["--input", str(f), "--out", str(out), "--quiet"])
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(len(res["sheets"]), 1)
            c = res["sheets"][0]["classification"]
            self.assertEqual((c["discipline"], c["floor"], c["drawing_type_code"]),
                             ("结构", "3层", "struct_column_plan"))


class TestOverrides(unittest.TestCase):
    def test_overrides(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            p = make_demo_dxf.build_demo(td / "demo.dxf", frames=True)
            overrides = [{} for _ in range(7)]
            overrides[1] = {"floor": "2层", "note": "人工确认：一层顶梁=二层楼面"}
            ov = td / "overrides.json"
            ov.write_text(json.dumps(overrides, ensure_ascii=False), encoding="utf-8")
            out = td / "out"
            cad_segmenter.main(["--input", str(p), "--out", str(out), "--quiet", "--overrides", str(ov)])
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            c = res["sheets"][1]["classification"]
            self.assertEqual(c["floor"], "2层")
            self.assertEqual(c["confidence"], 1.0)
            self.assertIn("人工覆写", c["reasoning"][-1])


class TestMcp(unittest.TestCase):
    def test_mcp_handshake_and_call(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            demo = make_demo_dxf.build_demo(td / "demo.dxf", frames=True)
            proc = subprocess.Popen(
                [sys.executable, str(ROOT / "mcp" / "server.py")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            def send(obj):
                proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                return json.loads(proc.stdout.readline())

            r = send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}}})
            self.assertIn("tools", r["result"]["capabilities"])
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            proc.stdin.flush()

            r = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            names = [t["name"] for t in r["result"]["tools"]]
            self.assertIn("segment_cad_drawing", names)

            r = send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                      "params": {"name": "list_cad_sheets", "arguments": {"input_path": str(demo)}}})
            payload = json.loads(r["result"]["content"][0]["text"])
            self.assertEqual(payload["sheet_count"] if "sheet_count" in payload else len(payload["sheets"]), 7)

            r = send({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                      "params": {"name": "classify_drawing_text",
                                 "arguments": {"text": "图名：一层梁配筋图 图号：结施-05 专业：结构"}}})
            payload = json.loads(r["result"]["content"][0]["text"])
            self.assertEqual(payload["drawing_type_code"], "struct_beam_plan")

            r = send({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                      "params": {"name": "segment_cad_drawing",
                                 "arguments": {"input_path": str(demo), "output_dir": str(td / "mcp_out")}}})
            payload = json.loads(r["result"]["content"][0]["text"])
            self.assertEqual(payload["sheet_count"], 7)
            self.assertTrue(Path(payload["files"]["report_md"]).exists())
            proc.stdin.close()
            proc.wait(timeout=10)
            self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)