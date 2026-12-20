#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.4.0 图纸范围门控 / 误判拦截 / 混层回退回归测试。

对应 BV1AAkpzZEJb 公开做法：
  - 内装子图、楼梯/节点详图、大样图、门窗表、总说明不产出主模型构件；
  - 楼梯结构详图里 12 个标准 GTJ-柱 标注归零（模拟“682 个柱归零”）；
  - 柱/梁/板/基础图混入的其他专业标注被拦截并计数；
  - 系统图只保留竖向立管与设备，拒绝水平段和“示意”文字；
  - 未知/0 图层、墙柱混层、梁板混层按文字语法回退识别；
  - 土建与安装正例均完整提取，GTJ/GQI 静态自检通过，报告含拦截统计与“识别量≠工程量”提示。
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

from cad_extract import _layer_role, _role_from_text, _sheet_scope, extract_from_segment_dir  # noqa: E402
from make_scope_guard_dxf import build_scope_guard_building  # noqa: E402
from model_builder import build_model_from_spec  # noqa: E402


class TestScopeGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_scope_guard_test_")
        cls.base = Path(cls.tmp.name)
        cls.cache_dir = cls.base / "ifc_cache"
        cls._old_cache_env = os.environ.get("CAD_MODELER_IFC_CACHE_DIR")
        os.environ["CAD_MODELER_IFC_CACHE_DIR"] = str(cls.cache_dir)
        cls.dxf = build_scope_guard_building(cls.base / "scope_guard_building.dxf")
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
        cls.ex = cls.spec["meta"]["extraction"]
        cls.scope = cls.ex["recognition"]["sheet_scope"]
        cls.by_name = {}
        for e in cls.spec["elements"]:
            cls.by_name.setdefault(e["name"], []).append(e)
        cls.out = cls.base / "model_out"
        cls.res = build_model_from_spec(cls.spec, str(cls.out), make_preview=False, strict_ifc=False)

    @classmethod
    def tearDownClass(cls):
        if cls._old_cache_env is None:
            os.environ.pop("CAD_MODELER_IFC_CACHE_DIR", None)
        else:
            os.environ["CAD_MODELER_IFC_CACHE_DIR"] = cls._old_cache_env
        cls.tmp.cleanup()

    def test_segment_26_sheets(self):
        self.assertEqual(len(self.seg_result["sheets"]), 26)
        titles = {s["classification"]["title"] for s in self.seg_result["sheets"]}
        for t in ("一层柱平法施工图", "一层墙柱平法施工图", "一层梁平法施工图",
                  "二层楼梯结构详图", "一层内装平面图", "一层给水系统图",
                  "一层卫生间给水大样图", "一层门窗表"):
            self.assertIn(t, titles)
        self.assertTrue(all(not (s.get("classification") or {}).get("needs_review")
                            for s in self.seg_result["sheets"]))

    def test_storeys_from_floor_table(self):
        st = {x["id"]: x for x in self.spec["storeys"]}
        self.assertEqual(set(st), {"BASE", "F1", "F2"})
        self.assertEqual(st["BASE"]["elevation"], -1.8)
        self.assertEqual(st["F1"]["height"], 4.2)
        self.assertEqual(st["F2"]["elevation"], 4.2)
        self.assertEqual(st["F2"]["height"], 3.6)
        self.assertEqual(self.ex["recognition"]["floor_table_rows"], 3)

    def test_civil_positive_components(self):
        self.assertEqual(len(self.spec["elements"]), 35)
        for n in ("KZ1", "KZ2", "KZ3", "KZ4", "KZ5", "Q1", "Q2", "MQ1", "MQ2",
                  "KL1", "KL2", "KL5", "LB1", "LB2", "LB5", "M1021", "C1518", "LT1",
                  "DJ01", "CT1", "ZH1", "JCL1"):
            self.assertIn(n, self.by_name, f"缺少正例构件 {n}")
        # 未知图层 0 / 平法标注 的文字回退
        self.assertEqual(self.by_name["KZ2"][0]["category"], "框架柱")
        self.assertEqual(self.by_name["KZ2"][0]["source"]["layer"], "0")
        self.assertEqual(self.by_name["KZ3"][0]["category"], "框架柱")
        self.assertEqual(self.by_name["KZ3"][0]["source"]["layer"], "平法标注")
        self.assertEqual(self.by_name["KL2"][0]["recognition_method"], "anchor")
        self.assertAlmostEqual(self.by_name["KL2"][0]["geometry"]["x2"], 12.0)
        # 墙柱混层 GTJ-墙柱：按文字形态区分 wall / column
        self.assertEqual(self.by_name["Q2"][0]["category"], "剪力墙")
        self.assertEqual(self.by_name["KZ4"][0]["category"], "框架柱")
        self.assertEqual(self.by_name["Q2"][0]["source"]["layer"], "GTJ-墙柱")
        self.assertEqual(self.by_name["KZ4"][0]["source"]["layer"], "GTJ-墙柱")
        # 板跨尺寸必须非零（对角轴网 A1-B2 / B1-C2）
        for n in ("LB1", "LB2", "LB5"):
            g = self.by_name[n][0]["geometry"]
            self.assertEqual((g["width"], g["depth"]), (6.0, 5.0))
        # 梁多行集中标注 + 原位标注
        kl1 = self.by_name["KL1"][0]
        self.assertEqual(kl1["recognition_method"], "multiline_concentrated")
        self.assertTrue(kl1["rebar"].get("original"))

    def test_mep_positive_and_system_restriction(self):
        # 平面正例
        self.assertEqual(len(self.by_name["JL-1"]), 2)  # 平面水平管 + 系统图竖向立管
        plan_jl = [e for e in self.by_name["JL-1"] if e["source"]["title"] == "一层给排水平面图"][0]
        sys_jl = [e for e in self.by_name["JL-1"] if e["source"]["title"] == "一层给水系统图"][0]
        self.assertAlmostEqual(plan_jl["geometry"]["x2"], 6.0)
        self.assertAlmostEqual(sys_jl["geometry"]["x1"], sys_jl["geometry"]["x2"])
        self.assertAlmostEqual(sys_jl["geometry"]["z2"], 8.0)
        self.assertEqual(len(self.by_name["AL1-WL"]), 2)  # 平面配管 + 系统图竖向配管
        sys_wl = [e for e in self.by_name["AL1-WL"] if e["source"]["title"] == "一层强电配电系统图"][0]
        self.assertAlmostEqual(sys_wl["geometry"]["z2"], 7.8)
        self.assertEqual(self.by_name["PY-1"][0]["category"], "防排烟风管")
        self.assertEqual(self.by_name["PY-2"][0]["source"]["title"], "一层排烟系统图")
        self.assertAlmostEqual(self.by_name["PY-2"][0]["geometry"]["z2"], 8.1)
        self.assertEqual(self.by_name["ZJF1"][0]["category"], "阀门")
        for n in ("AL1", "RD1", "KT1", "PYF1"):
            self.assertTrue(self.by_name[n][0]["discipline"] == "mep")
        # 系统图水平段 / 无标高示意文字被拦截
        self.assertNotIn("JL-9", self.by_name)
        self.assertNotIn("JL-99", self.by_name)
        self.assertNotIn("AL1-TR", self.by_name)
        self.assertNotIn("PY-3", self.by_name)

    def test_scope_guard_no_misidentified_elements(self):
        banned_titles = ("总说明", "内装", "天花", "地面铺装", "家具", "立面",
                         "楼梯结构详图", "梁柱节点详图", "给水大样", "门窗表")
        for e in self.spec["elements"]:
            title = e.get("source", {}).get("title", "")
            self.assertFalse(any(k in title for k in banned_titles),
                             f"非主模型图纸产出了构件：{e['name']} ← {title}")
        banned_prefixes = ("KZ9", "KZ8", "KZ7", "KZ6", "KZ80", "KZ701", "Q90", "Q99",
                           "KL8", "LB8", "LB9", "M8888", "C8888", "M999", "M90", "M89",
                           "JL-9", "JL-8", "ZJF9", "AL1-TR", "PY-3", "LT9")
        for n in self.by_name:
            self.assertFalse(n.startswith(banned_prefixes), f"误判构件未拦截：{n}")

    def test_scope_statistics_traceable(self):
        sc = self.scope
        self.assertEqual(sc["rejected_labels"], 60)
        self.assertEqual(sc["rejected_by_scope"]["interior_detail"], 24)
        self.assertEqual(sc["rejected_by_scope"]["node_detail"], 25)
        self.assertEqual(sc["rejected_by_scope"]["struct_column_plan"], 2)
        self.assertEqual(sc["rejected_by_scope"]["struct_beam_plan"], 2)
        self.assertEqual(sc["rejected_by_scope"]["struct_slab_plan"], 1)
        self.assertEqual(sc["rejected_by_scope"]["struct_foundation_plan"], 1)
        self.assertEqual(sc["rejected_by_scope"]["mep_system_non_vertical"], 4)
        self.assertEqual(len(sc["skipped_sheets"]), 11)
        self.assertEqual(len(sc["restricted_sheets"]), 3)
        self.assertEqual(sc["text_inferred_roles"], 6)
        self.assertEqual(sc["ambiguous_layer_texts"], 2)
        self.assertGreater(sc["ignored_layer_texts"], 0)
        self.assertEqual(self.ex["unmatched_count"], 0)

    def test_scope_rule_traceability_rerun(self):
        # 同一规则重跑结果完全一致（“发现误判→改规则→可重跑”）
        again = extract_from_segment_dir(str(self.seg_out))
        self.assertEqual(again["elements"], self.spec["elements"])
        self.assertEqual(again["meta"]["extraction"]["recognition"]["sheet_scope"], self.scope)
        # 直接验证规则边界
        self.assertEqual(_layer_role("GTJ-墙柱"), "wall_column")
        self.assertEqual(_layer_role("内装-门窗"), "ignore")
        self.assertEqual(_role_from_text("KZ4 500×500 4C25 C8@200(2) @A2"), "column")
        self.assertEqual(_role_from_text("Q2 200 4.2 V:C8@200 H:C8@200 @A2-B2"), "wall")
        sc = _sheet_scope({"title": "一层内装平面图", "drawing_type_code": "arch_floor_plan", "discipline": "建筑"})
        self.assertEqual(sc["kind"], "interior_detail")
        self.assertEqual(len(sc["allowed_roles"]), 0)
        sc2 = _sheet_scope({"title": "二层楼梯结构详图", "drawing_type_code": "struct_stair_detail", "discipline": "结构"})
        self.assertEqual(len(sc2["allowed_roles"]), 0)

    def test_model_report_and_glodon_audit(self):
        self.assertEqual(len(self.res["model"]["elements"]), 35)
        self.assertEqual(len({e["category"] for e in self.res["model"]["elements"]}), 22)
        self.assertTrue(self.res["glodon_audit"]["ok"], self.res["glodon_audit"]["failures"])
        self.assertFalse(self.res["glodon_audit"]["client_tested"])
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("## 九、识别质量与误判拦截（图纸范围门控）", rep)
        self.assertIn("被拦截标注：**60** 条", rep)
        self.assertIn("识别口径提醒", rep)
        self.assertIn("≠ 工程量", rep)
        self.assertIn("二层楼梯结构详图", rep)
        self.assertTrue((self.out / "building_model.ifc").exists())
        self.assertTrue((self.out / "glodon_cad" / "GTJ-BASE.dxf").exists())
        self.assertTrue((self.out / "glodon_cad" / "GTJ-F1.dxf").exists())
        self.assertTrue((self.out / "glodon_cad" / "GTJ-F2.dxf").exists())
        self.assertTrue((self.out / "glodon_cad" / "GQI-F1-消防.dxf").exists())
        self.assertEqual(self.res["revit_manifest"]["ifc_check"]["validation_errors"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)