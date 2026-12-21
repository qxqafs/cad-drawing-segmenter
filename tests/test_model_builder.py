#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.5.0 单元测试：演示图纸→分割→提取→建模→IFC/广联达桥接包。"""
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

import ezdxf  # noqa: E402

from cad_extract import extract_from_segment_dir  # noqa: E402
from make_demo_building_dxf import build_demo_building  # noqa: E402
from model_builder import build_model_from_spec  # noqa: E402
from model_schema import ModelValidationError, validate_model  # noqa: E402
from quantities import compute_quantities, parse_main_bars, parse_stirrup  # noqa: E402


class TestBuildingModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_model_test_")
        base = Path(cls.tmp.name)
        cls.dxf = build_demo_building(base / "demo_building.dxf")
        cls.seg_out = base / "seg_out"
        from cad_segmenter import main as seg_main
        # 直接调用分割主函数
        import cad_segmenter
        old_argv = sys.argv
        try:
            sys.argv = ["cad_segmenter.py", "--input", str(cls.dxf), "--out", str(cls.seg_out), "--quiet"]
            try:
                seg_main()
            except SystemExit as e:
                if e.code not in (0, None):
                    raise
        finally:
            sys.argv = old_argv
        cls.spec = extract_from_segment_dir(str(cls.seg_out))
        cls.model = validate_model(cls.spec)
        cls.qall = compute_quantities(cls.model)
        cls.out = base / "model_out"
        cls.res = build_model_from_spec(cls.spec, str(cls.out), make_preview=True)
        cls.base = base

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_extract_counts_and_classification(self):
        ex = self.spec["meta"]["extraction"]
        self.assertEqual(ex["sheets"], 23)
        self.assertEqual(ex["elements"], 150)
        self.assertEqual(ex["unmatched_count"], 0)
        kinds = {}
        for e in self.model["elements"]:
            kinds[e["category"]] = kinds.get(e["category"], 0) + 1
        self.assertEqual(kinds["框架柱"], 24)
        self.assertEqual(kinds["框架梁"], 17)
        self.assertEqual(kinds["屋面框架梁"], 17)
        self.assertEqual(kinds["基础梁"], 5)
        self.assertEqual(kinds["现浇板"], 12)
        self.assertEqual(kinds["独立基础"], 12)
        self.assertEqual(kinds["剪力墙"], 2)
        self.assertEqual(kinds["砌体墙"], 8)
        self.assertEqual(kinds["门"], 4)
        self.assertEqual(kinds["窗"], 6)
        self.assertEqual(kinds["楼梯"], 2)
        self.assertEqual(sum(v for k, v in kinds.items() if k.endswith(("管道", "风管", "桥架", "配管", "设备", "配电箱", "阀门"))), 41)

    def test_geometry_elevations_and_hosts(self):
        el = {e["id"]: e for e in self.model["elements"]}
        # 柱 A1 定位、二层标高
        col_f1 = next(e for e in self.model["elements"] if e["category"] == "框架柱" and e["storey"] == "F1" and abs(e["geometry"]["x"]) < 1e-6 and abs(e["geometry"]["y"]) < 1e-6)
        self.assertEqual(col_f1["geometry"]["width"], 0.5)
        self.assertEqual(col_f1["geometry"]["height"], 3.6)
        # 梁标高：F1 顶 3.6；F2 顶 7.2
        beams = [e for e in self.model["elements"] if e["kind"] == "beam" and e["category"] == "框架梁"]
        self.assertTrue(all(abs(e["geometry"]["z1"] - 3.6) < 1e-6 for e in beams))
        roof = [e for e in self.model["elements"] if e["category"] == "屋面框架梁"]
        self.assertTrue(roof and all(abs(e["geometry"]["z1"] - 7.2) < 1e-6 for e in roof))
        # 楼板 6×16m²×0.12=11.52 per floor
        slabs = [e for e in self.model["elements"] if e["kind"] == "slab"]
        self.assertEqual(len(slabs), 12)
        self.assertAlmostEqual(sum(self.qall["by_element"][e["id"]]["concrete_m3"] for e in slabs), 23.04, places=3)
        # 门窗宿主及砌体墙洞口扣减：MQ1 12×3.6×0.2=8.64 - 门1.0×2.1×0.2=0.42 = 8.22
        door = next(e for e in self.model["elements"] if e["storey"] == "F1" and e["name"] == "M1021")
        self.assertTrue(door["geometry"].get("host_id"))
        host = el[door["geometry"]["host_id"]]
        self.assertEqual(host["category"], "砌体墙")
        self.assertAlmostEqual(self.qall["by_element"][host["id"]]["masonry_m3"], 8.22, places=3)

    def test_quantities_and_formulas(self):
        t = self.qall["summary"]["totals"]
        # 框架柱：10 根 KZ1×2 层×0.9m³ + 2 根 KZ2×2 层×1.296m³ = 18 + 5.184 = 23.184
        self.assertAlmostEqual(t["concrete_m3"], 122.484, places=2)
        self.assertAlmostEqual(self.qall["summary"]["by_category"]["框架柱"]["concrete_m3"], 23.184, places=3)
        self.assertAlmostEqual(t["rebar_kg"], 15326.867, places=1)
        self.assertAlmostEqual(t["masonry_m3"], 47.658, places=2)
        self.assertAlmostEqual(t["length_m"], 572.2, places=1)
        col = next(e for e in self.model["elements"] if e["id"] == "F1-COL-01")
        q = self.qall["by_element"][col["id"]]
        self.assertEqual(len(q["rebar_details"]), 2)
        self.assertTrue(any("纵筋" in f for f in q["formulas"]))
        self.assertTrue(any("箍筋" in f for f in q["formulas"]))
        # 解析器
        bars = parse_main_bars("4C25+2C20")
        self.assertEqual([(b["count"], b["diameter_mm"]) for b in bars], [(4, 25.0), (2, 20.0)])
        st = parse_stirrup("C8@100/200(2)")
        self.assertEqual((st["spacing_dense_mm"], st["spacing_normal_mm"], st["legs"]), (100.0, 200.0, 2))

    def test_ifc_output_valid(self):
        ifc_path = self.out / "building_model.ifc"
        self.assertTrue(ifc_path.exists())
        try:
            import ifcopenshell
            import ifcopenshell.validate
            import logging
        except Exception:
            self.skipTest("ifcopenshell 未安装，跳过 IFC 校验")
        f = ifcopenshell.open(str(ifc_path))
        self.assertEqual(f.schema, "IFC4")
        counts = {t: len(f.by_type(t)) for t in ("IfcColumn", "IfcBeam", "IfcSlab", "IfcWall", "IfcFooting", "IfcDoor", "IfcWindow", "IfcStair", "IfcReinforcingBar", "IfcDuctSegment", "IfcPipeSegment", "IfcBuildingStorey")}
        self.assertEqual(counts["IfcColumn"], 24)
        self.assertEqual(counts["IfcFooting"], 12)
        self.assertEqual(counts["IfcSlab"], 12)
        self.assertEqual(counts["IfcStair"], 2)
        self.assertEqual(counts["IfcBuildingStorey"], 3)  # BASE + F1 + F2
        self.assertGreater(counts["IfcReinforcingBar"], 100)
        vol = sum(q.VolumeValue or 0 for q in f.by_type("IfcQuantityVolume"))
        rebar = sum(q.WeightValue or 0 for q in f.by_type("IfcQuantityWeight") if q.Name == "RebarWeight")
        self.assertAlmostEqual(vol, 170.142, places=1)  # 混凝土 122.484 + 砌体 47.658
        self.assertAlmostEqual(rebar, 15326.867, places=0)
        # v2.1 Revit/广联达增强：类型、材料、洞口、机电系统、中文转义
        self.assertEqual(len(f.by_type("IfcOpeningElement")), 10)
        self.assertEqual(len(f.by_type("IfcRelVoidsElement")), 10)
        # v2.7：管材按中文管材名区分（给水用PP-R/排水用PVC-U/镀锌钢管/焊接钢管/PC阻燃塑料管...），不再合并为单一 steel
        mats = {m.Name for m in f.by_type("IfcMaterial")}
        # v2.8：柱/梁纵筋按标注牌号挂接材质（新增 "HRB400 钢筋"）
        self.assertEqual(len(mats), 10)
        self.assertIn("HRB400 钢筋", mats)
        self.assertIn("C30 混凝土", mats)
        for mn in ("给水用PP-R", "排水用PVC-U", "镀锌钢管", "PC阻燃塑料管"):
            self.assertIn(mn, mats)
        self.assertEqual(len(f.by_type("IfcDistributionSystem")), 9)
        self.assertEqual(len(f.by_type("IfcPipeSegment")), 23)
        self.assertEqual(len(f.by_type("IfcDuctSegment")), 4)
        self.assertEqual(len(f.by_type("IfcCableCarrierSegment")), 8)
        self.assertEqual(len(f.by_type("IfcValve")), 1)
        self.assertEqual(len(f.by_type("IfcElectricDistributionBoard")), 2)  # AL1 配电箱 + RD1 弱电设备
        self.assertEqual(len(f.by_type("IfcFan")), 1)  # 排烟风机 PYF1
        self.assertEqual(len(f.by_type("IfcGeometricRepresentationSubContext")), 1)
        wall_names = {w.Name for w in f.by_type("IfcWall")}
        self.assertIn("剪力墙 Q1", wall_names)
        self.assertIn("砌体墙 MQ1", wall_names)
        col = next(c for c in f.by_type("IfcColumn") if c.Name == "框架柱 KZ1")
        self.assertEqual(col.IsTypedBy[0].RelatingType.Name, "框架柱 KZ1")
        raw = ifc_path.read_text(encoding="utf-8")
        self.assertIn("\\X2\\", raw)  # 中文按 STEP 标准转义
        # express rules
        logger = logging.getLogger("ifc_validate_test"); logger.setLevel(logging.CRITICAL)
        recs = []
        class H(logging.Handler):
            def emit(self, r): recs.append(r.getMessage())
        h = H(); logger.addHandler(h)
        ifcopenshell.validate.validate(f, logger, express_rules=True)
        self.assertEqual(len(recs), 0, f"IFC 校验错误：{recs[:3]}")

    def test_glodon_bridge_package(self):
        out = self.out
        for f in ("glodon_cad_import.dxf", "model_3d.dxf", "glodon/gtj_components.csv", "glodon/gqi_components.csv",
                  "glodon/rebar_schedule.csv", "glodon/model_elements.csv", "glodon/glodon_workbook.xlsx",
                  "glodon/glodon_import_guide.md", "glodon/glodon_bridge.json", "report.md", "preview.png", "quantities.json"):
            self.assertTrue((out / f).exists(), f)
        manifest = json.loads((out / "glodon/glodon_bridge.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["counts"]["gtj_rows"], 109)
        self.assertEqual(manifest["counts"]["gqi_rows"], 41)
        self.assertFalse(manifest["native_binary_written"])
        self.assertIn("gshmd", manifest["glodon_import_paths"]["gqi_from_gtj"])
        guide = (out / "glodon/glodon_import_guide.md").read_text(encoding="utf-8")
        self.assertIn("GTJ", guide); self.assertIn("GQI", guide); self.assertIn("gfc2", guide)
        try:
            from openpyxl import load_workbook
            wb = load_workbook(out / "glodon/glodon_workbook.xlsx", read_only=True)
            self.assertEqual(wb.sheetnames, ["GTJ土建构件", "GQI安装构件", "钢筋明细", "全部构件"])
        except ImportError:
            pass
        # DXF 图层与 audit
        d = ezdxf.readfile(str(out / "glodon_cad_import.dxf"))
        self.assertEqual(len(d.audit().errors), 0)
        layers = {e.dxf.layer for e in d.modelspace()}
        for lg in ("GTJ-轴网", "GTJ-柱边线", "GTJ-梁边线", "GTJ-板边线", "GTJ-墙边线", "GTJ-基础", "GTJ-门", "GTJ-窗",
                   "GQI-给水", "GQI-排水", "GQI-消防", "GQI-强电", "GQI-配管", "GQI-设备"):
            self.assertIn(lg, layers)
        d3 = ezdxf.readfile(str(out / "model_3d.dxf"))
        self.assertEqual(len(d3.audit().errors), 0)
        self.assertIn("IFC-钢筋", {e.dxf.layer for e in d3.modelspace()})
        # v2.2：逐层 GTJ + 逐层逐专业 GQI DXF 包与静态识别自检
        pkg = out / "glodon_cad"
        self.assertTrue((pkg / "GTJ-F1.dxf").exists())
        self.assertTrue((pkg / "GTJ-F2.dxf").exists())
        self.assertTrue((pkg / "GQI-F1-给排水.dxf").exists())
        pkgj = json.loads((pkg / "glodon_cad_package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkgj["gtj_file_count"], 3)  # BASE/F1/F2
        self.assertGreaterEqual(pkgj["gqi_file_count"], 6)
        audit = json.loads((out / "glodon/glodon_recognition_check.json").read_text(encoding="utf-8"))
        self.assertTrue(audit["ok"], audit["failures"][:5])
        self.assertEqual(audit["stats"]["gate_beam_concentrated_labels"], 39)
        # 单层 GTJ 梁标注为平法集中标注多行格式
        dg = ezdxf.readfile(str(pkg / "GTJ-F1.dxf"))
        beam_texts = [e.dxf.text for e in dg.modelspace().query("TEXT") if e.dxf.layer == "GTJ-梁标注"]
        self.assertTrue(any(t.startswith("KL1(1) 300×700") for t in beam_texts))
        self.assertTrue(any("C8@100/200(2)" == t for t in beam_texts))
        self.assertTrue(any(";" in t and "C" in t for t in beam_texts))

    def test_revit_handoff_package(self):
        hd = self.out / "revit_handoff"
        for f in ("revit_import.ifc", "revit_type_mapping.csv", "revit_ifc_class_map.csv",
                  "revit_glodon_import_guide.md", "revit_handoff.json", "revit_ifc_check.md"):
            self.assertTrue((hd / f).exists(), f)
        self.assertEqual((hd / "revit_import.ifc").read_bytes(), (self.out / "building_model.ifc").read_bytes())
        m = json.loads((hd / "revit_handoff.json").read_text(encoding="utf-8"))
        self.assertTrue(m["ready_for_revit"])
        self.assertEqual(m["counts"]["elements"], 150)
        self.assertEqual(m["naming"]["checked"], 150)
        self.assertEqual(m["naming"]["failed"], 0)
        self.assertEqual(m["ifc_check"]["schema"], "IFC4")
        self.assertEqual(m["ifc_check"]["validation_errors"], [])
        self.assertTrue(m["ifc_check"]["required_ok"])
        self.assertTrue(m["ifc_check"]["chinese_escaped"])
        self.assertFalse(m["native_glodon_test"])
        # 对照表
        import csv
        rows = list(csv.DictReader((hd / "revit_type_mapping.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(rows), 150)
        self.assertTrue(any(r["Revit类型名（建议）"] == "框架柱 KZ1" and r["广联达去向"] == "GTJ" for r in rows))
        self.assertTrue(any(r["Revit类型名（建议）"] == "给水管道 JL-1" and r["广联达去向"] == "GQI" for r in rows))
        self.assertTrue(all(r["Revit建议类别"] for r in rows))
        # 指南覆盖关键步骤
        g = (hd / "revit_glodon_import_guide.md").read_text(encoding="utf-8")
        for kw in ("文件", "打开", "IFC 选项", "另存为", "广联达BIM算量", "构件转化", "导入 GFC",
                   "Revit to GFC for GQI", "导入Revit三维实体", "gshmd", "链接 IFC"):
            self.assertIn(kw, g)
        # 类别汇总
        cm = list(csv.DictReader((hd / "revit_ifc_class_map.csv").open(encoding="utf-8-sig")))
        cdict = {r["IFC类"]: int(r["数量"]) for r in cm}
        self.assertEqual(cdict.get("IfcColumn"), 24)
        self.assertEqual(cdict.get("IfcPipeSegment"), 23)
        # glodon manifest 指向 revit 文件
        gm = json.loads((self.out / "glodon/glodon_bridge.json").read_text(encoding="utf-8"))
        self.assertIn("revit_import_guide", gm["files"])
        # 报告追加 Revit 章节
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("Revit → 广联达 GTJ / GQI", rep)
        self.assertIn("revit_handoff/revit_import.ifc", rep)

    def test_invalid_model_rejected(self):
        bad = {"storeys": [{"id": "F1", "name": "一层"}], "elements": [{"id": "x", "category": "不存在的构件", "storey": "F1", "geometry": {"x": 0, "y": 0}}]}
        with self.assertRaises(ModelValidationError):
            validate_model(bad)

    def test_preview_and_report(self):
        self.assertTrue((self.out / "preview.png").stat().st_size > 10000)
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("150", rep); self.assertIn("广联达 GTJ / GQI", rep); self.assertIn("待人工复核项", rep)


if __name__ == "__main__":
    unittest.main(verbosity=2)
