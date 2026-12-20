#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.4.0 真实施工图风格（脏数据）识别回归测试。

覆盖：非标准中文图层、多行梁平法集中标注、无 @轴号 坐标推断、梁原位标注、
全角/乘号/%%132 归一化、KL(2A) 悬挑跨、暗柱别名/端柱、楼层表覆盖层高、
门窗最近墙宿主、给排水管段推断、基础梁多行标注、IFC 快速校验缓存。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "cad-building-modeler" / "scripts"
SEG = ROOT / "skills" / "cad-drawing-segmenter" / "scripts"
for p in (str(SKILL), str(SEG)):
    if p not in sys.path:
        sys.path.insert(0, p)

from cad_extract import extract_from_segment_dir, normalize_cad_text  # noqa: E402
from make_realworld_building_dxf import build_realworld_building  # noqa: E402


class TestRealworldRecognition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_realworld_test_")
        cls.base = Path(cls.tmp.name)
        cls.cache_dir = cls.base / "ifc_cache"
        cls._old_cache_env = os.environ.get("CAD_MODELER_IFC_CACHE_DIR")
        os.environ["CAD_MODELER_IFC_CACHE_DIR"] = str(cls.cache_dir)
        cls.dxf = build_realworld_building(cls.base / "realworld_building.dxf")
        cls.seg_out = cls.base / "seg_out"
        import cad_segmenter
        old_argv = sys.argv
        try:
            sys.argv = ["cad_segmenter.py", "--input", str(cls.dxf), "--out", str(cls.seg_out), "--quiet"]
            try:
                cad_segmenter.main()
            except SystemExit as e:
                if e.code not in (0, None):
                    raise
        finally:
            sys.argv = old_argv
        cls.seg_result = json.loads((cls.seg_out / "result.json").read_text(encoding="utf-8"))
        cls.spec = extract_from_segment_dir(str(cls.seg_out))
        cls.by_name = {}
        for e in cls.spec["elements"]:
            cls.by_name.setdefault(e["name"], []).append(e)

    @classmethod
    def tearDownClass(cls):
        if cls._old_cache_env is None:
            os.environ.pop("CAD_MODELER_IFC_CACHE_DIR", None)
        else:
            os.environ["CAD_MODELER_IFC_CACHE_DIR"] = cls._old_cache_env
        cls.tmp.cleanup()

    def one(self, name):
        items = self.by_name.get(name) or []
        self.assertTrue(items, f"未找到构件 {name}；已有名称：{sorted(self.by_name)}")
        return items[0]

    def test_segment_11_sheets(self):
        self.assertEqual(len(self.seg_result["sheets"]), 11)
        titles = {s["classification"]["title"] for s in self.seg_result["sheets"]}
        self.assertIn("一层梁平法施工图", titles)
        self.assertIn("屋面层板平法施工图", titles)
        self.assertIn("一层给排水平面图", titles)
        self.assertTrue(all(not (s.get("classification") or {}).get("needs_review") for s in self.seg_result["sheets"]))

    def test_floor_table_overrides_storey_heights(self):
        self.assertEqual(len(self.spec["storeys"]), 4)
        st = {x["id"]: x for x in self.spec["storeys"]}
        self.assertEqual(st["BASE"]["elevation"], -1.8)
        self.assertEqual(st["F1"]["elevation"], 0.0)
        self.assertEqual(st["F1"]["height"], 4.5)  # 楼层表 4.500 覆盖墙标注里的 4.5/默认推断
        self.assertEqual(st["F2"]["elevation"], 4.5)
        self.assertEqual(st["F2"]["height"], 3.6)
        self.assertEqual(st["RF"]["elevation"], 8.1)
        self.assertEqual(st["RF"]["height"], 3.0)
        ex = self.spec["meta"]["extraction"]
        self.assertEqual(ex["recognition"]["floor_table_rows"], 4)

    def test_text_normalization(self):
        self.assertEqual(normalize_cad_text("ＫＺ２ ６００＊６００ 4%%13225"), "KZ2 600×600 4C25")
        self.assertEqual(normalize_cad_text("KL1(2) 300x700 C8@100/200(2) @A1-B2"),
                         "KL1(2) 300×700 C8@100/200(2) @A1-B2")
        self.assertIn("BASE -1.800 1.800", normalize_cad_text("BASE -1.800 1.800"))

    def test_columns_aliases_and_fullwidth(self):
        self.assertEqual(self.one("KZ2")["category"], "框架柱")
        self.assertEqual(self.one("KZ2")["geometry"]["width"], 0.6)
        self.assertEqual(self.one("GHJ1")["category"], "暗柱")
        self.assertEqual(self.one("YBZ2")["category"], "暗柱")
        self.assertEqual(self.one("GHJ3")["category"], "暗柱")
        self.assertEqual(self.one("DZ1")["category"], "端柱")
        self.assertEqual(self.one("GZ1")["category"], "构造柱")
        for n in ("KZ1", "KZ2", "GHJ1", "YBZ2", "DZ1", "GZ1", "GHJ3"):
            e = self.one(n)
            self.assertEqual(e["recognition_method"], "inferred_grid_point")
            self.assertTrue(e["rebar"].get("main"))
            self.assertTrue(e["rebar"].get("stirrup"))

    def test_multiline_beam_and_original_annotations(self):
        kl1 = self.one("KL1")
        self.assertEqual(kl1["recognition_method"], "multiline_concentrated")
        self.assertEqual(kl1["rebar"]["stirrup"], "C8@100/200(2)")
        self.assertEqual(kl1["rebar"]["top"], "2C25")
        self.assertEqual(kl1["rebar"]["bottom"], "3C25")
        self.assertEqual(kl1["rebar"]["side"], "4C12")
        self.assertEqual(kl1["rebar"].get("original"), ["4C25"])
        self.assertEqual(kl1["span_count"], 2)
        self.assertEqual(kl1["cantilever"], 1)
        self.assertAlmostEqual(kl1["geometry"]["y1"], 0.0)
        self.assertAlmostEqual(kl1["geometry"]["x2"], 6.0)
        kl2 = self.one("KL2")
        self.assertEqual(kl2["recognition_method"], "inferred_span")
        self.assertEqual(kl2["rebar"].get("original"), ["2C22"])
        self.assertAlmostEqual(kl2["geometry"]["x1"], 6.0)
        self.assertAlmostEqual(kl2["geometry"]["y2"], 5.0)
        # 带 @轴号 的普通单行梁保持 anchor；屋面框架梁分类
        l1_f1 = next(e for e in self.by_name["L1"] if e["storey"] == "F1")
        self.assertEqual(l1_f1["recognition_method"], "anchor")
        self.assertEqual(l1_f1["category"], "非框架梁")
        self.assertEqual(self.one("WKL1")["category"], "屋面框架梁")
        self.assertEqual(self.one("WKL1")["rebar"]["bottom"], "4C25")
        rec = self.spec["meta"]["extraction"]["recognition"]
        self.assertEqual(rec["multiline_clusters"], 2)  # KL1 + JCL1
        self.assertEqual(rec["original_annotations"], 2)
        self.assertEqual(rec["unmatched_count"] if "unmatched_count" in rec else self.spec["meta"]["extraction"]["unmatched_count"], 0)

    def test_foundation_and_slab_inference(self):
        lb1 = self.one("LB1")
        self.assertEqual(lb1["recognition_method"], "inferred_bay")
        self.assertAlmostEqual(lb1["geometry"]["x"], 0.0)
        self.assertAlmostEqual(lb1["geometry"]["y"], 0.0)
        self.assertAlmostEqual(lb1["geometry"]["width"], 6.0)
        self.assertAlmostEqual(lb1["geometry"]["depth"], 5.0)
        self.assertEqual(lb1["rebar"]["bottom_x"], "C8@150")
        self.assertEqual(lb1["rebar"]["top_y"], "C8@150")
        self.assertEqual(self.one("XB1")["category"], "悬挑板")
        self.assertEqual(self.one("WB1")["storey"], "RF")
        self.assertEqual(self.one("DJ01")["category"], "独立基础")
        self.assertEqual(self.one("CT1")["category"], "承台")
        self.assertEqual(self.one("ZH1")["category"], "桩")
        jcl = self.one("JCL1")
        self.assertEqual(jcl["category"], "基础梁")
        self.assertEqual(jcl["recognition_method"], "multiline_concentrated")
        self.assertEqual(jcl["rebar"]["bottom"], "3C25")
        # 基础标高：JCL1 z1=0，底 z=0-0.7；基础在 ±0.000 以下
        self.assertAlmostEqual(jcl["geometry"]["z1"], 0.0)
        self.assertLess(self.one("DJ01")["geometry"]["z"] + self.one("DJ01")["geometry"]["height"], 0.001)

    def test_opening_hosts_and_mep_inference(self):
        door, win = self.one("M1021"), self.one("C1518")
        self.assertEqual(door["category"], "门")
        self.assertEqual(win["category"], "窗")
        self.assertEqual(door["recognition_method"], "inferred_wall")
        self.assertEqual(door["geometry"]["host_id"], win["geometry"]["host_id"])
        host = next(e for e in self.spec["elements"] if e["id"] == door["geometry"]["host_id"])
        self.assertEqual(host["name"], "MQ1")
        jl = self.one("JL-1")
        self.assertEqual(jl["category"], "给水管道")
        self.assertEqual(jl["recognition_method"], "inferred_span")
        self.assertEqual(jl["geometry"]["diameter_mm"], 50)
        self.assertAlmostEqual(jl["geometry"]["x1"], 0.0)
        self.assertAlmostEqual(jl["geometry"]["x2"], 6.0)
        wl = self.one("WL-1")
        self.assertEqual(wl["category"], "排水管道")
        self.assertAlmostEqual(wl["geometry"]["y2"], 5.0)
        self.assertEqual(wl["geometry"]["diameter_mm"], 100)

    def test_model_build_and_ifc_cache(self):
        from model_builder import build_model_from_spec
        from export_revit_bridge import _ifc_checks
        out = self.base / "model_out"
        res = build_model_from_spec(self.spec, str(out), make_preview=False, strict_ifc=False)
        self.assertTrue(res["glodon_audit"]["ok"], res["glodon_audit"]["failures"][:5])
        rm = res["revit_manifest"]
        self.assertTrue(rm["ready_for_revit"])
        self.assertEqual(rm["ifc_check"]["validation_errors"], [])
        self.assertFalse(rm["ifc_check"]["express_rules_checked"])
        self.assertEqual(rm["ifc_check"]["validation_mode"], "basic")
        self.assertEqual(rm["ifc_check"]["counts"].get("IfcColumn"), 7)
        self.assertEqual(rm["ifc_check"]["counts"].get("IfcDoor"), 1)
        self.assertEqual(rm["ifc_check"]["counts"].get("IfcWindow"), 1)
        # 缓存：第二次相同 IFC 内容直接命中
        ifc = out / "building_model.ifc"
        c2 = _ifc_checks(ifc, strict=False)
        self.assertEqual(c2["cache_hit"], "basic")
        self.assertEqual(c2["validation_errors"], [])
        # IFC 类映射识别端柱/暗柱类型名
        mapping = (out / "revit_handoff" / "revit_type_mapping.csv").read_text(encoding="utf-8-sig")
        self.assertIn("端柱 DZ1", mapping)
        self.assertIn("暗柱 GHJ1", mapping)
        # 楼板按楼层表 4.5 顶标高
        slab = next(e for e in res["model"]["elements"] if e["name"] == "LB1")
        self.assertAlmostEqual(slab["geometry"]["z"], 4.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
