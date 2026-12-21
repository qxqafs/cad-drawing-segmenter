#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.7.0 安装专业回归测试：管径体系、管材种类、连接方式、立管平面↔系统图合并、GQI 立管/管材表。"""
import csv
import json
import math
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
import mep_rules  # noqa: E402
import cad_extract  # noqa: E402
from make_complex_building_dxf import build_complex_building  # noqa: E402
from model_builder import build_model_from_spec  # noqa: E402


class TestMepRules(unittest.TestCase):
    def test_pipe_diameter_and_material_rules(self):
        # DN 公称直径：PP-R 给水 DN50 → 外径 63；钢管按对照表；De 为公称外径，给水塑料反查 DN
        r = mep_rules.resolve_pipe_attributes("给水", "", "DN50")
        self.assertEqual((r["pipe_type"], r["connection"], r["dn_mm"], r["outer_diameter_mm"]), ("给水用PP-R", "热熔连接", 50.0, 63))
        r = mep_rules.resolve_pipe_attributes("给水", "", "De32")
        self.assertEqual((r["pipe_type"], r["connection"], r["diameter_label"], r["dn_mm"], r["outer_diameter_mm"]),
                         ("给水用PP-R", "热熔连接", "De32", 25.0, 32.0))
        r = mep_rules.resolve_pipe_attributes("排水", "污水", "De110")
        self.assertEqual((r["pipe_type"], r["connection"], r["dn_mm"], r["outer_diameter_mm"]),
                         ("排水用PVC-U", "胶粘连接", 110.0, 110.0))
        r = mep_rules.resolve_pipe_attributes("排水", "污水", "De75")
        self.assertEqual((r["pipe_type"], r["connection"], r["dn_mm"], r["outer_diameter_mm"]),
                         ("排水用PVC-U", "胶粘连接", 75.0, 75.0))
        # 消防镀锌钢管：≤DN100 螺纹，>DN100 沟槽；外径取真实对照值
        r = mep_rules.resolve_pipe_attributes("消防", "消火栓", "DN150")
        self.assertEqual((r["pipe_type"], r["connection"], r["outer_diameter_mm"], r["wall_thickness_mm"]),
                         ("镀锌钢管", "沟槽连接", 168.3, 5.0))
        r = mep_rules.resolve_pipe_attributes("消防", "消火栓", "DN65")
        self.assertEqual((r["pipe_type"], r["connection"], r["outer_diameter_mm"], r["wall_thickness_mm"]),
                         ("镀锌钢管", "螺纹连接", 76.1, 4.0))
        # 空调水/采暖：焊接钢管 ≤DN32 螺纹，>DN32 焊接
        r = mep_rules.resolve_pipe_attributes("空调水", "冷冻水", "DN80")
        self.assertEqual((r["pipe_type"], r["connection"], r["outer_diameter_mm"], r["wall_thickness_mm"]),
                         ("焊接钢管", "焊接连接", 88.9, 4.0))
        r = mep_rules.resolve_pipe_attributes("采暖", "", "DN32")
        self.assertEqual((r["pipe_type"], r["connection"], r["outer_diameter_mm"]),
                         ("焊接钢管", "螺纹连接", 42.4))
        # Φ/D×t：外径×壁厚；Φ 保留为管道外径；dn小写按外径体系
        r = mep_rules.resolve_pipe_attributes("给水", "", "Φ108×4")
        self.assertEqual((r["pipe_type"], r["connection"], r["dn_mm"], r["outer_diameter_mm"], r["wall_thickness_mm"]),
                         ("焊接钢管", "焊接连接", 100.0, 108.0, 4.0))
        p = mep_rules.parse_diameter_spec("dn110×3.2", "排水")
        self.assertEqual((p["outer_mm"], p["wall_mm"], p["diameter_system"]), (110.0, 3.2, "dn"))
        # 显式管材/连接方式覆盖默认值
        r = mep_rules.resolve_pipe_attributes("给水", "", "DN50", material_hint="镀锌钢管", connection_hint="沟槽连接")
        self.assertEqual((r["pipe_type"], r["connection"]), ("镀锌钢管", "沟槽连接"))

    def test_conduit_rules_and_text_normalize(self):
        exp = {"PC25": ("PC", "套管粘接"), "JDG20": ("JDG", "紧定连接"), "KBG20": ("KBG", "扣压连接"),
               "SC32": ("SC", "螺纹/套管连接"), "MT20": ("MT", "螺纹连接"), "FPC20": ("FPC", "套管连接")}
        for spec, (ct, conn) in exp.items():
            r = mep_rules.parse_conduit_attributes(spec)
            self.assertEqual((r["conduit_type"], r["connection"], r["diameter_label"]), (ct, conn, spec))
        r = mep_rules.parse_conduit_attributes("JDG20", "4根 WDZ-BYJ-3×2.5")
        self.assertEqual((r["wires"], r["wire_spec"]), (4, "BYJ-3×2.5"))
        # 管道 Φ 保留，配筋 Φ 仍归一为 C
        self.assertEqual(cad_extract.normalize_cad_text("Φ108×4"), "Φ108×4")
        self.assertEqual(cad_extract.normalize_cad_text("dn110×3.2"), "dn110×3.2")
        self.assertEqual(cad_extract.normalize_cad_text("4Φ25"), "4C25")
        self.assertEqual(cad_extract.normalize_cad_text("Φ8@200"), "C8@200")
        self.assertEqual(cad_extract.normalize_cad_text("JL-2 De 32"), "JL-2 De32")
        self.assertEqual(cad_extract.normalize_cad_text("JDG 20"), "JDG20")
        # 立管标注解析：必须含“立管”，拒绝水平管与“系统示意”
        pm = mep_rules.parse_riser_plan_marker("WL-1 De110 排水用PVC-U 立管 @B3")
        self.assertEqual((pm["name"], pm["grid"], pm["material_hint"]), ("WL-1", "B3", "pvc_u"))
        sl = mep_rules.parse_riser_system_line("JL-1 DN50 0.000~15.000 立管")
        self.assertEqual((sl["name"], sl["spec"], sl["z1"], sl["z2"]), ("JL-1", "DN50", 0.0, 15.0))
        self.assertIsNone(mep_rules.parse_riser_system_line("JL-1 DN50 水平管"))
        self.assertIsNone(mep_rules.parse_riser_system_line("系统示意"))


    def test_riser_rows_partial_sources_status(self):
        storeys = [{"id": "F1", "name": "一层", "elevation": 0.0, "height": 4.0},
                   {"id": "F2", "name": "二层", "elevation": 4.0, "height": 4.0}]
        base = {"kind": "pipe", "category": "给水管道", "discipline": "mep", "system": "给水", "subsystem": "给水",
                "pipe_type": "给水用PP-R", "material_cn": "给水用PP-R", "connection": "热熔连接",
                "geometry": {"x1": 1.0, "y1": 2.0, "z1": 0.0, "x2": 1.0, "y2": 2.0, "z2": 8.0, "diameter_mm": 50.0,
                             "dn_mm": 50.0, "outer_diameter_mm": 63.0, "diameter_label": "DN50", "diameter_system": "DN"},
                "is_riser": True, "spans_storeys": ["F1", "F2"]}
        plan_only = dict(base, name="JL-P", system_no="JL-P", riser_source={"plan": {"text": "JL-P DN50 立管 @A1"}},
                        riser_note="仅平面标记（缺系统图，按标记楼层底→最高层顶）")
        sys_only = dict(base, name="JL-S", system_no="JL-S", riser_source={"system": {"text": "JL-S DN50 0.000~8.000 立管"}},
                        riser_note="缺平面立管标记")
        rows = mep_rules.riser_rows([plan_only, sys_only], storeys)
        self.assertEqual(len(rows), 2)
        rp, rs = rows
        self.assertEqual((rp["平面标记"], rp["系统图立管"]), ("有", "缺失"))
        self.assertIn("缺系统图立管参数", rp["对应状态"])
        self.assertEqual((rs["平面标记"], rs["系统图立管"]), ("缺失", "有"))
        self.assertIn("缺平面立管标记", rs["对应状态"])
        self.assertEqual((rp["服务楼层"], rp["起点标高(m)"], rp["终点标高(m)"]), ("一层/二层", 0.0, 8.0))


class TestComplexMepV27(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_mep_v27_")
        base = Path(cls.tmp.name)
        cls.dxf = build_complex_building(base / "complex_building.dxf")
        cls.seg_out = base / "seg_out"
        from cad_segmenter import main as seg_main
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
        cls.spec = cad_extract.extract_from_segment_dir(str(cls.seg_out))
        cls.out = base / "model_out"
        cls.res = build_model_from_spec(cls.spec, str(cls.out), make_preview=True)
        cls.model = cls.res["model"]
        cls.qall = cls.res["quantities"]
        cls.by_name = {}
        for e in cls.model["elements"]:
            if e.get("is_riser") or e["name"] in {"ZJF1", "ZJF2"} or (e["kind"] == "conduit" and e["storey"] == "F1") or (e["kind"] == "pipe" and e["storey"] == "F1"):
                cls.by_name.setdefault(e["name"], []).append(e)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _riser(self, name):
        return next(e for e in self.model["elements"] if e["name"] == name and e.get("is_riser"))

    def test_extract_risers_merge_and_pipe_attributes(self):
        ex = self.spec["meta"]["extraction"]
        self.assertEqual(ex["elements"], 480)
        self.assertEqual(ex["unmatched_count"], 0)
        ms = ex["recognition"]["mep"]
        self.assertEqual((ms["plan_markers"], ms["system_risers"], ms["risers"], ms["merged"]), (28, 7, 7, 7))
        self.assertEqual((ms["plan_only"], ms["system_only"]), (0, 0))
        self.assertEqual(ms["pipe_types"].get("给水用PP-R"), 14)
        self.assertEqual(ms["pipe_types"].get("排水用PVC-U"), 10)
        self.assertEqual(ms["connections"].get("沟槽连接"), 5)
        self.assertEqual(ms["connections"].get("螺纹连接"), 5)
        self.assertEqual(ms["connections"].get("焊接连接"), 13)
        # 7 根跨层立管均由平面圆标记 + 系统图立管合并
        exp = {
            "JL-1": ("给水", "给水用PP-R", "热熔连接", "DN50", 50.0, 63.0, "A1", ["F1", "F2", "F3", "F4"]),
            "JL-2": ("给水", "给水用PP-R", "热熔连接", "De32", 25.0, 32.0, "B1", ["F1", "F2", "F3", "F4"]),
            "WL-1": ("排水", "排水用PVC-U", "胶粘连接", "De110", 110.0, 110.0, "B3", ["F1", "F2", "F3", "F4"]),
            "WL-2": ("排水", "排水用PVC-U", "胶粘连接", "De75", 75.0, 75.0, "E2", ["F1", "F2", "F3", "F4"]),
            "XL-1": ("消防", "镀锌钢管", "沟槽连接", "DN150", 150.0, 168.3, "E1", ["F1", "F2", "F3", "F4"]),
            "XL-2": ("消防", "镀锌钢管", "螺纹连接", "DN65", 65.0, 76.1, "A2", ["F1", "F2", "F3", "F4"]),
            "KT-1": ("空调水", "焊接钢管", "焊接连接", "DN80", 80.0, 88.9, "D2", ["F1", "F2", "F3", "F4"]),
        }
        self.assertEqual(len([e for e in self.model["elements"] if e.get("is_riser")]), 7)
        for name, (sysname, ptype, conn, label, dn, od, grid, spans) in exp.items():
            e = self._riser(name)
            g = e["geometry"]
            self.assertEqual((e["system"], e["pipe_type"], e["connection"], g["diameter_label"]), (sysname, ptype, conn, label), name)
            self.assertEqual((g["dn_mm"], g["outer_diameter_mm"]), (dn, od), name)
            self.assertEqual((e["riser_grid"], e["spans_storeys"]), (grid, spans), name)
            self.assertEqual((g["x1"], g["y1"], g["x2"], g["y2"]), (g["x1"], g["y1"], g["x1"], g["y1"]), name)
            self.assertEqual((g["z1"], g["z2"]), (0.0, 15.0), name)
            self.assertIn("plan", e["riser_source"]); self.assertIn("system", e["riser_source"])
        self.assertAlmostEqual(self._riser("XL-1")["geometry"]["wall_thickness_mm"], 5.0)
        self.assertAlmostEqual(self._riser("KT-1")["geometry"]["wall_thickness_mm"], 4.0)
        # 阀门继承最近管道系统/管材/连接；配管保留 PC25 与穿线根数
        zjf = self.by_name["ZJF1"][0]
        self.assertEqual((zjf["system"], zjf["pipe_type"], zjf["connection"]), ("给水", "给水用PP-R", "热熔连接"))
        cond = self.by_name["AL1-WL"][0]
        self.assertEqual((cond["conduit_type"], cond["material_cn"], cond["connection"], cond["geometry"]["diameter_label"]), ("PC", "PC阻燃塑料管", "套管粘接", "PC25"))
        self.assertEqual(cond["geometry"]["wires"], 3)

    def test_quantities_use_outer_diameter_and_pipe_type(self):
        q = self.qall["by_element"]
        # De32 给水 PP-R：表面积按真实外径 32mm，不按公称 DN25 或 DN32 混算
        e = next(x for x in self.model["elements"] if x["kind"] == "pipe" and x["name"] == "JL-2" and x["storey"] == "F1")
        L = q[e["id"]]["length_m"]
        self.assertAlmostEqual(q[e["id"]]["surface_m2"], math.pi * 0.032 * L, places=2)
        self.assertEqual(q[e["id"]]["weight_kg"], 0.0)  # 非钢管不计钢管理论重量
        self.assertEqual(q[e["id"]]["diameter_label"], "De32")
        # DN150 镀锌钢管：按 0.02466×(168.3−5.0)×5.0×L 计重
        e2 = next(x for x in self.model["elements"] if x["kind"] == "pipe" and x["name"] == "XL-1" and x["storey"] == "F1")
        L2 = q[e2["id"]]["length_m"]
        self.assertAlmostEqual(q[e2["id"]]["weight_kg"], 0.02466 * (168.3 - 5.0) * 5.0 * L2, places=2)
        s = self.qall["summary"]
        self.assertIn("给水用PP-R", s["mep_by_pipe_type"])
        self.assertEqual(s["mep_by_pipe_type"]["镀锌钢管"]["riser_count"], 2)
        self.assertEqual(s["mep_by_pipe_type"]["焊接钢管"]["riser_length_m"], 15.0)
        self.assertIn("热熔连接", s["mep_by_connection"])
        self.assertIn("沟槽连接", s["mep_by_connection"])

    def test_gqi_tables_workbook_and_schematics(self):
        gl = self.out / "glodon"
        for fn in ("gqi_riser_table.csv", "gqi_pipe_schedule.csv", "gqi_design_notes.csv", "gqi_mep_rules.csv", "gqi_mep_workbook.xlsx"):
            self.assertTrue((gl / fn).exists(), fn)
        # 原 4 表工作簿保持 4 个工作表不变
        from openpyxl import load_workbook
        wb = load_workbook(gl / "glodon_workbook.xlsx", read_only=True)
        self.assertEqual(wb.sheetnames, ["GTJ土建构件", "GQI安装构件", "钢筋明细", "全部构件"])
        wb.close()
        wb = load_workbook(gl / "gqi_mep_workbook.xlsx", read_only=True)
        self.assertEqual(wb.sheetnames, ["GQI立管表", "GQI管道规格与管材", "GQI设计说明建议", "GQI规则依据"])
        wb.close()
        riser_rows = list(csv.DictReader((gl / "gqi_riser_table.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(riser_rows), 7)
        for r in riser_rows:
            self.assertEqual((r["平面标记"], r["系统图立管"], r["对应状态"]), ("有", "有", "平面图↔系统图已对应"), r["系统编号"])
            self.assertIn("一层/二层/三层/四层", r["服务楼层"])
            self.assertEqual((r["起点标高(m)"], r["终点标高(m)"], r["立管高度(m)"]), ("0.0", "15.0", "15.0"))
        rmap = {r["系统编号"]: r for r in riser_rows}
        self.assertEqual((rmap["JL-2"]["原图管径标注"], rmap["JL-2"]["管道规格(mm_GQI数值)"], rmap["JL-2"]["外径(mm)"]), ("De32", "25.0", "32.0"))
        self.assertEqual((rmap["XL-1"]["连接方式"], rmap["XL-1"]["外径(mm)"]), ("沟槽连接", "168.3"))
        comp_rows = list(csv.DictReader((gl / "gqi_components.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(comp_rows), 119)
        emap = {e["id"]: e for e in self.model["elements"]}
        for r in comp_rows:
            if emap[r["构件ID"]]["kind"] in {"pipe", "conduit", "valve"}:
                self.assertTrue(r["管材种类"], r["构件名称/编号"])
                self.assertTrue(r["连接方式"], r["构件名称/编号"])
                self.assertTrue(r["原图管径标注"], r["构件名称/编号"])
        sched = list(csv.DictReader((gl / "gqi_pipe_schedule.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(sched), 9)
        self.assertTrue(any(r["原图管径标注"] == "De32" and r["管道类型(材质)"] == "给水用PP-R" and r["连接方式"] == "热熔连接" for r in sched))
        notes = list(csv.DictReader((gl / "gqi_design_notes.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(notes), 5)
        self.assertTrue(any(r["材质"] == "镀锌钢管" and r["管径条件"] == ">DN100" and r["连接方式"] == "沟槽连接" for r in notes))
        # GQI 系统示意图：按专业 3 个；立管竖线 + 起终标高标注
        sysdir = self.out / "glodon_cad" / "gqi_system"
        self.assertEqual(sorted(p.name for p in sysdir.glob("*.dxf")), ["GQI-系统图-暖通.dxf", "GQI-系统图-消防.dxf", "GQI-系统图-给排水.dxf"])
        doc = ezdxf.readfile(str(sysdir / "GQI-系统图-给排水.dxf"))
        texts = {t.dxf.text for t in doc.modelspace().query("TEXT MTEXT")}
        for exp in ("JL-1 DN50 0.000~15.000 立管", "JL-2 De32 0.000~15.000 立管", "WL-1 De110 0.000~15.000 立管", "WL-2 De75 0.000~15.000 立管"):
            self.assertIn(exp, texts)
        # 平面 GQI 文件：跨层立管在 F1~F4 均出现，圆半径 120 + “编号 管径 立管”+ 高度说明
        for sid in ("F1", "F2", "F3", "F4"):
            d = ezdxf.readfile(str(self.out / "glodon_cad" / f"GQI-{sid}-给排水.dxf"))
            ts = {t.dxf.text for t in d.modelspace().query("TEXT MTEXT")}
            self.assertIn("JL-1 DN50 立管", ts, sid)
            self.assertIn("WL-1 De110 立管", ts, sid)
            self.assertIn("立管 H=15m", ts, sid)
            circles = [c for c in d.modelspace().query("CIRCLE") if c.dxf.layer == "GQI-给水" and abs(c.dxf.radius - 120.0) < 1e-6]
            self.assertGreaterEqual(len(circles), 2, sid)  # JL-1 + JL-2
        d = ezdxf.readfile(str(self.out / "glodon_cad" / "GQI-F1-消防.dxf"))
        ts = {t.dxf.text for t in d.modelspace().query("TEXT MTEXT")}
        self.assertIn("XL-1 DN150 立管", ts)
        self.assertIn("XL-2 DN65 立管", ts)
        self.assertNotIn("WL-1 De110 立管", ts)
        d = ezdxf.readfile(str(self.out / "glodon_cad" / "GQI-F1-暖通.dxf"))
        self.assertIn("KT-1 DN80 立管", {t.dxf.text for t in d.modelspace().query("TEXT MTEXT")})

    def test_audit_report_guide_bridge_and_ifc(self):
        ga = self.res["glodon_audit"]
        self.assertTrue(ga["ok"], ga["failures"][:5])
        st = ga["stats"]
        self.assertEqual((st["gqi_risers_checked"], st["gqi_risers_merged"], st["gqi_riser_table_rows"]), (7, 7, 7))
        self.assertEqual((st["gqi_system_dxf_files"], st["gqi_system_dxf_errors"], st["gqi_system_label_missing"]), (3, 0, 0))
        self.assertEqual((st["gqi_riser_missing_circle"], st["gqi_pipe_attr_missing"], st["gqi_missing_labels"]), (0, 0, 0))
        self.assertEqual(st["gqi_pipe_schedule_rows"], 9)
        pkg = json.loads((self.out / "glodon_cad" / "glodon_cad_package.json").read_text(encoding="utf-8"))
        self.assertEqual((pkg["gqi_file_count"], pkg["gqi_system_file_count"]), (20, 3))
        bridge = json.loads((self.out / "glodon" / "glodon_bridge.json").read_text(encoding="utf-8"))
        for k in ("gqi_riser_table_csv", "gqi_pipe_schedule_csv", "gqi_design_notes_csv", "gqi_mep_rules_csv", "gqi_mep_workbook"):
            self.assertIn(k, bridge["files"])
        self.assertEqual(bridge["counts"]["gqi_risers"], 7)
        self.assertEqual(bridge["mep_summary"]["risers"], 7)
        self.assertIn("给水用PP-R", bridge["mep_summary"]["pipe_types"])
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        for kw in ("6.2 管材种类与连接方式汇总", "6.3 立管表", "6.4 管道规格与管材表", "6.5 GQI 设计说明信息建议",
                   "给水用PP-R", "沟槽连接", "gqi_system/GQI-系统图-<专业>.dxf", "gqi_mep_workbook.xlsx"):
            self.assertIn(kw, rep)
        guide = (self.out / "glodon" / "glodon_import_guide.md").read_text(encoding="utf-8")
        for kw in ("设计说明信息", "水系统图", "gqi_riser_table.csv", "GQI-系统图-给排水.dxf", "布置变径立管", "gqi_design_notes.csv", "De32"):
            self.assertIn(kw, guide)
        rguide = (self.out / "revit_handoff" / "revit_glodon_import_guide.md").read_text(encoding="utf-8")
        for kw in ("4.3 v2.7 安装管径", "Pset_Glodon", "给水用PP-R", "RiserBaseZ", "gqi_riser_table.csv"):
            self.assertIn(kw, rguide)
        rows = list(csv.DictReader((self.out / "revit_handoff" / "revit_type_mapping.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(rows), 480)
        jl1 = next(r for r in rows if r["图面编号"] == "JL-1" and r["是否立管"] == "是")
        self.assertEqual((jl1["管材种类"], jl1["连接方式"], jl1["原图管径标注"], jl1["公称直径DN(mm)"]), ("给水用PP-R", "热熔连接", "DN50", "50.0"))
        # IFC：中文管材材质、立管竖向高 15m 属性、Pset_Glodon 新字段（文本核对即可；有 ifcopenshell 时再读结构）
        ifc_txt = (self.out / "building_model.ifc").read_text(encoding="utf-8")
        for kw in ("IFCPIPESEGMENT", "PipeType", "Connection", "DiameterLabel", "IsRiser", "RiserBaseZ", "RiserTopZ", "SpansStoreys", "OuterDiameter_mm"):
            self.assertTrue(kw in ifc_txt, kw)
        try:
            import ifcopenshell
            f = ifcopenshell.open(str(self.out / "building_model.ifc"))
            mats = {m.Name for m in f.by_type("IfcMaterial")}
            for mn in ("给水用PP-R", "排水用PVC-U", "镀锌钢管", "焊接钢管", "PC阻燃塑料管"):
                self.assertIn(mn, mats)
            self.assertEqual(len(f.by_type("IfcDistributionSystem")), 11)
            self.assertEqual(len(f.by_type("IfcPipeSegment")), 47)
        except ImportError:
            pass


if __name__ == "__main__":
    unittest.main(verbosity=2)