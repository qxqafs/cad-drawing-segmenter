#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.5.0 复杂图纸验证：63 张四层框架-剪力墙综合楼 → 建模 → GTJ/GQI 格式自检。"""
import json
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

from cad_extract import extract_from_segment_dir  # noqa: E402
from make_complex_building_dxf import build_complex_building  # noqa: E402
from model_builder import build_model_from_spec  # noqa: E402
from model_schema import validate_model  # noqa: E402
from quantities import compute_quantities  # noqa: E402


class TestComplexBuilding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_complex_test_")
        base = Path(cls.tmp.name)
        cls.dxf = build_complex_building(base / "complex_building.dxf")
        cls.seg_out = base / "seg_out"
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
        cls.model = validate_model(cls.spec)
        cls.qall = compute_quantities(cls.model)
        cls.out = base / "model_out"
        cls.res = build_model_from_spec(cls.spec, str(cls.out), make_preview=False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_segment_63_sheets(self):
        self.assertEqual(len(self.seg_result["sheets"]), 63)
        self.assertTrue(all(not (s.get("classification") or {}).get("needs_review") for s in self.seg_result["sheets"]))
        floors = {s["classification"].get("floor") for s in self.seg_result["sheets"]}
        self.assertTrue({"基础层", "1层", "2层", "3层", "4层", "屋面层"}.issubset(floors))

    def test_extract_dynamic_storeys_and_categories(self):
        self.assertEqual(len(self.spec["storeys"]), 6)
        st = {x["id"]: x for x in self.spec["storeys"]}
        self.assertEqual(st["BASE"]["elevation"], -1.8)
        self.assertEqual(st["F1"]["height"], 4.2)
        self.assertEqual(st["F2"]["elevation"], 4.2)
        self.assertEqual(st["RF"]["elevation"], 15.0)
        self.assertEqual(st["RF"]["height"], 3.0)
        ex = self.spec["meta"]["extraction"]
        self.assertEqual(ex["sheets"], 63)
        self.assertEqual(ex["elements"], 480)
        self.assertEqual(ex["unmatched_count"], 0)
        cats = {e["category"] for e in self.spec["elements"]}
        required = {
            "框架柱", "构造柱", "暗柱", "框架梁", "屋面框架梁", "非框架梁", "连梁", "圈梁", "过梁",
            "基础梁", "现浇板", "悬挑板", "剪力墙", "砌体墙", "门", "窗", "楼梯",
            "独立基础", "条形基础", "筏板基础", "承台", "桩",
            "给水管道", "排水管道", "消防管道", "空调水管道", "空调风管", "防排烟风管", "通风风管",
            "电缆桥架", "电气配管", "配电箱", "弱电设备", "消防设备", "消防电设备", "给水设备", "暖通设备", "阀门",
        }
        self.assertTrue(required.issubset(cats), sorted(required - cats))
        self.assertEqual(sum(1 for e in self.spec["elements"] if e["kind"] in {"door", "window"}), 35)
        self.assertTrue(all(e["geometry"].get("host_id") for e in self.spec["elements"] if e["kind"] in {"door", "window"}))

    def test_foundation_and_storey_elevations(self):
        foot = next(e for e in self.model["elements"] if e["kind"] == "footing")
        self.assertLess(foot["geometry"]["z"] + foot["geometry"]["height"], 0.001)  # 基础在 ±0.000 以下
        pile = next(e for e in self.model["elements"] if e["kind"] == "pile")
        self.assertLess(pile["geometry"]["z"], -5.0)
        beam_f1 = next(e for e in self.model["elements"] if e["kind"] == "beam" and e["storey"] == "F1" and e["category"] == "框架梁")
        self.assertEqual(beam_f1["geometry"]["z1"], 4.2)  # F1 顶 = 4.2
        wall_f1 = next(e for e in self.model["elements"] if e["kind"] == "wall" and e["storey"] == "F1")
        self.assertEqual(wall_f1["geometry"]["height"], 4.2)

    def test_ifc_valid_and_complex_classes(self):
        try:
            import ifcopenshell
            import ifcopenshell.validate
            import logging
        except Exception:
            self.skipTest("ifcopenshell 未安装，跳过 IFC 校验")
        p = self.out / "building_model.ifc"
        f = ifcopenshell.open(str(p))
        counts = {t: len(f.by_type(t)) for t in (
            "IfcBuildingStorey", "IfcColumn", "IfcBeam", "IfcSlab", "IfcWall", "IfcFooting", "IfcPile",
            "IfcDoor", "IfcWindow", "IfcStair", "IfcPipeSegment", "IfcDuctSegment", "IfcCableCarrierSegment",
            "IfcValve", "IfcFan", "IfcElectricDistributionBoard", "IfcBuildingElementProxy",
            "IfcOpeningElement", "IfcRelVoidsElement", "IfcDistributionSystem", "IfcMaterial", "IfcReinforcingBar",
        )}
        expected = {
            "IfcBuildingStorey": 6, "IfcColumn": 84, "IfcBeam": 134, "IfcSlab": 49, "IfcWall": 35,
            "IfcFooting": 17, "IfcPile": 2, "IfcDoor": 13, "IfcWindow": 22, "IfcStair": 5,
            "IfcPipeSegment": 47, "IfcDuctSegment": 16, "IfcCableCarrierSegment": 29, "IfcValve": 2,
            "IfcFan": 4, "IfcElectricDistributionBoard": 16, "IfcBuildingElementProxy": 5,
            "IfcOpeningElement": 35, "IfcRelVoidsElement": 35, "IfcDistributionSystem": 11, "IfcMaterial": 14,
        }
        for k, v in expected.items():
            self.assertEqual(counts[k], v, k)
        # v2.8：混凝土按强度等级+抗渗分材质，钢筋按牌号分材质
        mats = {m.Name for m in f.by_type("IfcMaterial")}
        for nm in ("C25 混凝土", "C30 混凝土", "C35 混凝土", "C35 P8 混凝土", "C40 混凝土", "HRB400 钢筋"):
            self.assertIn(nm, mats)
        self.assertGreater(counts["IfcReinforcingBar"], 1000)
        logger = logging.getLogger("ifc_complex_test"); logger.setLevel(logging.CRITICAL)
        recs = []
        class H(logging.Handler):
            def emit(self, r): recs.append(r.getMessage())
        h = H(); logger.addHandler(h)
        ifcopenshell.validate.validate(f, logger, express_rules=True)
        self.assertEqual(len(recs), 0, recs[:3])
        storeys = {s.Name: s.Elevation for s in f.by_type("IfcBuildingStorey") if s.Name}
        self.assertTrue(any("一层" in k for k in storeys if k))

    def test_revit_and_glodon_packages(self):
        checks = self.res.get("glodon_audit")
        self.assertIsNotNone(checks)
        self.assertTrue(checks["ok"], checks["failures"][:10])
        st = checks["stats"]
        self.assertEqual(st["gate_plan_dxf_files"], 6)  # BASE/F1/F2/F3/F4/RF
        self.assertEqual(st["gqi_plan_dxf_files"], 20)
        self.assertEqual(st["gate_beam_concentrated_labels"], 134)
        self.assertEqual(st["gqi_missing_labels"], 0)
        self.assertEqual(st["gate_dxf_audit_errors"], 0)
        self.assertEqual(st["gqi_dxf_audit_errors"], 0)
        rm = self.res["revit_manifest"]
        self.assertTrue(rm["ready_for_revit"])
        self.assertEqual(rm["naming"]["checked"], 480)
        self.assertEqual(rm["naming"]["failed"], 0)
        self.assertEqual(rm["ifc_check"]["validation_errors"], [])
        self.assertEqual(rm["ifc_check"]["counts"].get("IfcFan"), 4)
        self.assertEqual(rm["ifc_check"]["counts"].get("IfcElectricDistributionBoard"), 16)
        self.assertTrue((self.out / "glodon_cad/GTJ-BASE.dxf").exists())
        self.assertTrue((self.out / "glodon_cad/GTJ-RF.dxf").exists())
        self.assertTrue((self.out / "glodon_cad/GQI-F4-消防电.dxf").exists())
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("广联达 GTJ / GQI 识别前格式自检", rep)


if __name__ == "__main__":
    unittest.main(verbosity=2)