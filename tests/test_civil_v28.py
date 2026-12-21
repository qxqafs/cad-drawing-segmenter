#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.8.0 土建专项测试：柱/墙内部钢筋、混凝土强度等级/抗渗/种类、保护层、算量、IFC 与 GTJ 导出。"""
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

import civil_rules  # noqa: E402


class TestCivilRulesV28(unittest.TestCase):
    """规则库单元测试：混凝土/保护层/锚固/柱墙配筋解析。"""

    def test_01_concrete_tag_and_strip_not_confuse_rebar(self):
        # 4C25 是钢筋，不是混凝土 C25；只有独立 Cxx 或带 P/F 的才是混凝土
        self.assertIsNone(civil_rules.parse_concrete_tag("KZ1 500×500 4C25 C8@100/200(2)"))
        self.assertIsNone(civil_rules.parse_concrete_tag("KL1 300×700 4C25;6C25"))
        t = civil_rules.parse_concrete_tag("基础 C35(P8)")
        self.assertEqual((t["grade"], t["durability"]), ("C35", "P8"))
        self.assertEqual(civil_rules.parse_concrete_tag("抗渗混凝土 C30 P6")["durability"], "P6")
        self.assertEqual(civil_rules.parse_concrete_tag("C30 F200")["durability"], "F200")
        cleaned, grade, dur = civil_rules.strip_concrete_tokens("KZ2 600×600 C40 角筋4C25 B边2C22")
        self.assertEqual((grade, dur), ("C40", ""))
        self.assertIn("角筋4C25", cleaned)
        self.assertNotIn(" C40 ", cleaned)
        # 非法等级不匹配
        for bad in ("C10", "C12", "C100", "C0"):
            self.assertIsNone(civil_rules.parse_concrete_tag(f"混凝土{bad}"), bad)

    def test_02_concrete_notes_table_and_priority(self):
        storeys = [{"id": i} for i in ("BASE", "F1", "F2", "F3", "F4", "RF")]
        texts = [
            "抗震等级：三级；混凝土采用预拌商品混凝土。",
            "混凝土：基础垫层C20，基础C35(P8)，构造柱、圈梁、过梁C25，框架柱C40，墙柱C40，梁板C30，楼梯C25。",
            "保护层厚度：基础40mm，柱20mm，梁板20mm，剪力墙20mm。",
            "楼层 墙柱 梁板 楼梯",
            "1~2层 C40 C30 C25",
            "3~4层 C35 C30 C25",
            "屋面层 C30 C30 C30",
        ]
        doc = civil_rules.parse_concrete_notes(texts, storeys)
        self.assertEqual(doc["default_grade"], "C30")
        self.assertEqual(doc["mix"], "预拌混凝土（商品混凝土）")
        self.assertEqual(doc["seismic_level"], "三级")
        self.assertEqual(len(doc["table_rows"]), 9)
        # 表格分层规则
        r = civil_rules.resolve_concrete("剪力墙", "wall", "F1", "", doc)
        self.assertEqual((r["concrete_grade"], r["concrete_type"], r["concrete_mix"]), ("C40", "现浇混凝土", "预拌混凝土（商品混凝土）"))
        self.assertIn("1~2层", r["concrete_grade_source"])
        r = civil_rules.resolve_concrete("剪力墙", "wall", "F3", "", doc)
        self.assertEqual(r["concrete_grade"], "C35")
        self.assertEqual(civil_rules.resolve_concrete("暗柱", "column", "F4", "", doc)["concrete_grade"], "C35")
        self.assertEqual(civil_rules.resolve_concrete("端柱", "column", "F2", "", doc)["concrete_grade"], "C40")
        self.assertEqual(civil_rules.resolve_concrete("剪力墙", "wall", "RF", "", doc)["concrete_grade"], "C30")
        # 专指度：圈梁/过梁 C25 高于分层“梁板 C30”；框架柱 C40 高于分层“墙柱”
        self.assertEqual(civil_rules.resolve_concrete("圈梁", "beam", "F1", "", doc)["concrete_grade"], "C25")
        self.assertEqual(civil_rules.resolve_concrete("过梁", "beam", "F3", "", doc)["concrete_grade"], "C25")
        self.assertEqual(civil_rules.resolve_concrete("框架梁", "beam", "F2", "", doc)["concrete_grade"], "C30")
        self.assertEqual(civil_rules.resolve_concrete("框架柱", "column", "F3", "", doc)["concrete_grade"], "C40")
        self.assertEqual(civil_rules.resolve_concrete("构造柱", "column", "F1", "", doc)["concrete_grade"], "C25")
        self.assertEqual(civil_rules.resolve_concrete("楼梯", "stair", "F1", "", doc)["concrete_grade"], "C25")
        self.assertEqual(civil_rules.resolve_concrete("楼梯", "stair", "RF", "", doc)["concrete_grade"], "C30")
        # 基础抗渗 P8；桩不在“基础”组内，由调用方回退（未显式时默认 C30）
        f = civil_rules.resolve_concrete("承台", "pile_cap", "BASE", "", doc)
        self.assertEqual((f["concrete_grade"], f["concrete_durability"]), ("C35", "P8"))
        self.assertEqual(civil_rules.resolve_concrete("独立基础", "footing", "BASE", "", doc)["concrete_grade"], "C35")
        # 原位显式优先
        r = civil_rules.resolve_concrete("框架柱", "column", "F1", "C45", doc, "P6")
        self.assertEqual((r["concrete_grade"], r["concrete_durability"], r["concrete_grade_source"]), ("C45", "P6", "构件原位标注"))
        # 砌体墙不适用
        self.assertEqual(civil_rules.resolve_concrete("砌体墙", "wall", "F1", "", doc)["concrete_grade"], "")
        # 保护层
        cov = civil_rules.parse_cover_notes(texts)
        d = {x["category"]: x["mm"] for x in cov}
        for cat in ("独立基础", "条形基础", "筏板基础", "承台"):
            self.assertEqual(d[cat], 40, cat)
        for cat in ("框架柱", "构造柱", "暗柱", "端柱"):
            self.assertEqual(d[cat], 20, cat)
        for cat in ("框架梁", "连梁", "现浇板", "剪力墙"):
            self.assertEqual(d[cat], 20, cat)

    def test_03_defaults_without_notes(self):
        storeys = [{"id": "F1"}, {"id": "F2"}]
        doc = civil_rules.parse_concrete_notes([], storeys)
        self.assertEqual(doc["rules"], [])
        r = civil_rules.resolve_concrete("框架柱", "column", "F1", "", doc)
        self.assertEqual(r["concrete_grade"], "C30")
        self.assertIn("默认值", r["concrete_grade_source"])
        self.assertEqual(civil_rules.resolve_cover("框架柱", "column", {"cover_rules": []})[0], 25)
        # 仅“未注明C30”文字说明，按默认处理
        doc2 = civil_rules.parse_concrete_notes(["其余未注明构件混凝土强度等级C30"], storeys)
        self.assertEqual(doc2["default_grade"], "C30")

    def test_04_anchorage_code_table(self):
        f = civil_rules.anchorage_factor
        self.assertEqual(f("C30", "HRB400", 20, ""), 35)
        self.assertEqual(f("C30", "HRB400", 20, "三级"), 37)      # 35×1.05=36.75→37
        self.assertEqual(f("C30", "HRB400", 20, "二级"), 40)      # 35×1.15=40.25→40
        self.assertEqual(f("C30", "HRB400", 20, "一级"), 40)
        self.assertEqual(f("C30", "HRB400", 20, "四级"), 35)
        self.assertEqual(f("C35", "HRB400", 22, "三级"), 34)      # 32×1.05=33.6→34
        self.assertEqual(f("C40", "HRB400", 25, "三级"), 30)      # 29×1.05=30.45→30
        self.assertEqual(f("C40", "HRB400", 25, ""), 29)
        self.assertEqual(f("C30", "HRB400", 28, ""), 39)          # d>25 表
        self.assertEqual(f("C30", "HRB400", 28, "三级"), 41)      # 39×1.05=40.95→41
        self.assertEqual(f("C30", "HPB300", 10, ""), 30)
        self.assertEqual(f("C30", "HRB500", 25, ""), 43)
        # fixed 模式尊重手工设置
        self.assertEqual(f("C30", "HRB400", 25, "三级", {"bar_anchor_mode": "fixed", "bar_anchor_factor": 35}), 35)

    def test_05_column_rebar_parsing(self):
        rb = civil_rules.parse_column_rebar(
            "KZ2 600×600 角筋4C25 B边2C22 H边2C22 箍筋C10@100/200(4×4) 节点区C12@100(4×4) 拉筋C6@400")
        self.assertEqual(rb["corner"], "4C25")
        self.assertEqual(rb["b_side"], "2C22")
        self.assertEqual(rb["h_side"], "2C22")
        self.assertEqual(rb["main"], "4C25+8C22")                 # 角筋 + B边每侧×2 + H边每侧×2
        self.assertEqual(rb["main_detail"]["b_side"]["multiplier"], 2)
        self.assertEqual(rb["stirrup"], "C10@100/200(4×4)")
        self.assertEqual((rb["stirrup_legs_b"], rb["stirrup_legs_h"]), (4, 4))
        self.assertEqual(rb["stirrup_type"], "复合箍筋（4×4）")
        self.assertEqual(rb["joint_stirrup"], "C12@100(4×4)")
        self.assertEqual(rb["tie"], "C6@400")
        self.assertEqual((rb["tie_diameter_mm"], rb["tie_spacing_mm"]), (6.0, 400.0))
        self.assertIn("未注明", rb["tie_layout"])
        self.assertEqual(rb["longitudinal_grade"], "HRB400")
        # 全部纵筋 / 无标签多组
        rb2 = civil_rules.parse_column_rebar("GZ1 300×300 4C14 C6@100/200(2)")
        self.assertEqual((rb2["main"], rb2["stirrup"], rb2["stirrup_legs"]), ("4C14", "C6@100/200(2)", 2))
        rb3 = civil_rules.parse_column_rebar("4C25 2C22 2C20 C8@100/200(2)")
        self.assertEqual((rb3["corner"], rb3["b_side"], rb3["h_side"]), ("4C25", "2C22", "2C20"))
        self.assertEqual(rb3["main"], "4C25+4C22+4C20")
        rb4 = civil_rules.parse_column_rebar("8C25 C10@100/200(4×4)")
        self.assertEqual(rb4["main"], "8C25")
        self.assertEqual(rb4["stirrup_legs"], 4)
        # 带混凝土等级时先剥离，避免当钢筋
        rb5 = civil_rules.parse_column_rebar("C40 角筋4C25 B边2C20 H边2C20 箍筋C8@100/200(2)")
        self.assertEqual(rb5["main"], "4C25+8C20")
        # 拉筋梅花/双向
        rb6 = civil_rules.parse_column_rebar("KZ3 500×500 角筋4C20 B边1C18 H边1C18 箍筋C8@100(2) 拉筋C6@600×600(梅花)")
        self.assertEqual(rb6["tie_layout"], "梅花布置")
        self.assertEqual(rb6["tie_spec"]["layout_factor"], 2.0)

    def test_06_wall_rebar_and_edge_member(self):
        rb = civil_rules.parse_wall_rebar("Q1 200 4.2 V:C12@200 H:C10@200 拉筋C6@600×600(梅花)")
        self.assertEqual(rb["horizontal"], "C10@200")
        self.assertEqual(rb["vertical"], "C12@200")
        self.assertEqual(rb["tie"], "C6@600×600(梅花)")
        self.assertEqual((rb["tie_spacing_x_mm"], rb["tie_spacing_y_mm"]), (600.0, 600.0))
        self.assertEqual(rb["tie_layout"], "梅花布置")
        self.assertEqual(rb["tie_layout_factor"], 2.0)
        self.assertEqual(rb["faces"], 2)
        self.assertEqual(rb["horizontal_grade"], "HRB400")
        rb2 = civil_rules.parse_wall_rebar("V:C10@200 H:C8@200 拉筋C8@400×400(双向)")
        self.assertEqual((rb2["horizontal"], rb2["vertical"]), ("C8@200", "C10@200"))
        self.assertEqual(rb2["tie_layout_factor"], 1.0)
        self.assertIn("双向", rb2["tie_layout"])
        # 无标签顺序：水平 / 竖向 / 拉筋
        rb3 = civil_rules.parse_wall_rebar("C12@200 C12@200 C6@600×600(梅花)")
        self.assertEqual((rb3["horizontal"], rb3["vertical"], rb3["tie"]), ("C12@200", "C12@200", "C6@600×600(梅花)"))
        # 边缘构件类型
        exp = {
            "YBZ1": "约束边缘构件", "YAZ2": "约束边缘构件", "YQZ1": "约束边缘构件",
            "GBZ1": "构造边缘构件", "GAZ1": "构造边缘构件", "GQZ2": "构造边缘构件",
            "AZ1": "非边缘暗柱", "DZ1": "端柱", "FBZ1": "扶壁柱", "KZ1": "",
        }
        for name, want in exp.items():
            self.assertEqual(civil_rules.parse_wall_edge_member_type(name), want, name)
        # 摘要文本包含角筋/B边/H边/箍筋/节点区/拉筋
        rb_kz2 = civil_rules.parse_column_rebar(
            "KZ2 600×600 角筋4C25 B边2C22 H边2C22 箍筋C10@100/200(4×4) 节点区C12@100(4×4) 拉筋C6@400")
        s = civil_rules.rebar_summary_text(rb_kz2)
        self.assertIn("角筋4C25", s)
        self.assertIn("B边每侧2C22", s)
        self.assertIn("=4C25+8C22", s)
        self.assertIn("复合箍筋（4×4）", s)
        self.assertIn("节点区箍筋=C12@100(4×4)", s)
        self.assertIn("拉筋=C6@400", s)


class TestCivilComplexV28(unittest.TestCase):
    """63 张复杂综合楼端到端：设计说明/楼层表 → 柱墙配筋 → 算量 → IFC/Revit/GTJ。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="cad_civil_v28_")
        base = Path(cls.tmp.name)
        cls.base = base
        from make_complex_building_dxf import build_complex_building
        from cad_extract import extract_from_segment_dir
        from model_schema import validate_model
        from quantities import compute_quantities
        from model_builder import build_model_from_spec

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
        cls.spec = extract_from_segment_dir(str(cls.seg_out))
        cls.model = validate_model(cls.spec)
        cls.qall = compute_quantities(cls.model)
        cls.by_key = {}
        for e in cls.model["elements"]:
            cls.by_key.setdefault((e["storey"], e["name"]), []).append(e)
        cls.out = base / "model_out"
        cls.res = build_model_from_spec(cls.spec, str(cls.out), make_preview=False, strict_ifc=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _one(self, storey, name):
        els = self.by_key.get((storey, name), [])
        self.assertTrue(els, f"未找到构件 {storey}/{name}")
        return els[0]

    def test_01_design_notes_and_storey_grades(self):
        ex = self.spec["meta"]["extraction"]
        self.assertEqual((ex["sheets"], ex["elements"], ex["unmatched_count"]), (63, 480, 0))
        cn = self.model["meta"]["civil_notes"]
        self.assertEqual(cn["default_grade"], "C30")
        self.assertEqual(cn["mix"], "预拌混凝土（商品混凝土）")
        self.assertEqual(cn["seismic_level"], "三级")
        self.assertEqual(len(cn["table_rows"]), 9)
        # 楼层表 → 构件等级（F1/F2 墙柱 C40；F3/F4 墙柱 C35；屋面 C30）
        q1, q3, q9 = self._one("F1", "Q1"), self._one("F3", "Q3"), self._one("RF", "Q9")
        self.assertEqual((q1["concrete_grade"], q1["concrete_durability"], q1["concrete_cover_mm"]), ("C40", "", 20))
        self.assertEqual((q3["concrete_grade"], q3["concrete_cover_mm"]), ("C35", 20))
        self.assertEqual((q9["concrete_grade"], q9["concrete_cover_mm"]), ("C30", 20))
        self.assertIn("1~2层", q1["concrete_grade_source"])
        self.assertIn("3~4层", q3["concrete_grade_source"])
        # 柱类型与混凝土
        kz1 = self._one("F1", "KZ1")
        kz2 = self._one("F1", "KZ2")
        gz1 = self._one("F1", "GZ1")
        az1 = self._one("F1", "AZ1")
        ybz1 = self._one("F1", "YBZ1")
        gbz1 = self._one("F1", "GBZ1")
        dz1 = self._one("F1", "DZ1")
        self.assertEqual((kz1["category"], kz1["concrete_grade"], kz1["concrete_cover_mm"]), ("框架柱", "C40", 20))
        self.assertEqual((kz2["category"], kz2["concrete_grade"], kz1["concrete_type"], kz1["concrete_mix"]), ("框架柱", "C40", "现浇混凝土", "预拌混凝土（商品混凝土）"))
        self.assertEqual((gz1["category"], gz1["concrete_grade"]), ("构造柱", "C25"))
        self.assertEqual((az1["category"], az1["wall_member_type"], az1["concrete_grade"]), ("暗柱", "非边缘暗柱", "C40"))
        self.assertEqual((ybz1["category"], ybz1["wall_member_type"]), ("暗柱", "约束边缘构件"))
        self.assertEqual((gbz1["category"], gbz1["wall_member_type"]), ("暗柱", "构造边缘构件"))
        self.assertEqual((dz1["category"], dz1["wall_member_type"]), ("端柱", "端柱"))
        # 上部楼层墙柱 C35
        self.assertEqual(self._one("F3", "AZ1")["concrete_grade"], "C35")
        self.assertEqual(self._one("F3", "DZ1")["concrete_grade"], "C35")
        self.assertEqual(self._one("F3", "YBZ1")["concrete_grade"], "C35")
        # 框架柱全楼 C40（通用“框架柱C40”）
        self.assertEqual(self._one("F3", "KZ2")["concrete_grade"], "C40")
        # 基础 C35 P8 + 保护层 40；桩无抗渗回退 C35；承台 C35 P8
        ct = self._one("BASE", "CT1")
        fb = self._one("BASE", "FB1")
        dj = self._one("BASE", "DJ01")
        zh = self._one("BASE", "ZH1")
        self.assertEqual((ct["category"], ct["concrete_grade"], ct["concrete_durability"], ct["concrete_cover_mm"]), ("承台", "C35", "P8", 40))
        self.assertEqual((fb["concrete_grade"], fb["concrete_durability"], fb["concrete_cover_mm"]), ("C35", "P8", 40))
        self.assertEqual((dj["concrete_grade"], dj["concrete_durability"], dj["concrete_cover_mm"]), ("C35", "P8", 40))
        self.assertEqual((zh["category"], zh["concrete_grade"], zh["concrete_durability"]), ("桩", "C35", ""))
        # 圈梁/过梁 C25 专指度高于分层梁板 C30
        self.assertEqual(self._one("F1", "QL1")["concrete_grade"], "C25")
        self.assertEqual(self._one("F1", "GL1")["concrete_grade"], "C25")
        # 框架梁/板/楼梯：F1 梁板 C30；楼梯 F1 C25，屋面 C30
        self.assertEqual(self._one("F1", "KL1")["concrete_grade"], "C30")
        self.assertEqual(self._one("F1", "LB1")["concrete_grade"], "C30")
        self.assertEqual(self._one("F1", "LT1")["concrete_grade"], "C25")
        self.assertEqual(self._one("RF", "LT5")["concrete_grade"], "C30")
        # 梁/板保护层 20
        self.assertEqual((self._one("F1", "KL1")["concrete_cover_mm"], self._one("F1", "LB1")["concrete_cover_mm"]), (20, 20))

    def test_02_column_rebar_extracted_every_type(self):
        kz1 = self._one("F1", "KZ1")["rebar"]
        self.assertEqual((kz1["corner"], kz1["b_side"], kz1["h_side"], kz1["main"]), ("4C25", "2C20", "2C20", "4C25+8C20"))
        self.assertEqual((kz1["stirrup"], kz1["stirrup_type"], kz1["stirrup_legs"]), ("C8@100/200(2)", "2肢箍筋", 2))
        kz2 = self._one("F1", "KZ2")["rebar"]
        self.assertEqual((kz2["corner"], kz2["b_side"], kz2["h_side"], kz2["main"]), ("4C25", "2C22", "2C22", "4C25+8C22"))
        self.assertEqual((kz2["stirrup"], kz2["stirrup_type"]), ("C10@100/200(4×4)", "复合箍筋（4×4）"))
        self.assertEqual((kz2["stirrup_legs_b"], kz2["stirrup_legs_h"]), (4, 4))
        self.assertEqual((kz2["joint_stirrup"], kz2["joint_stirrup_spec"]["legs_b"], kz2["joint_stirrup_spec"]["legs_h"]), ("C12@100(4×4)", 4, 4))
        self.assertEqual((kz2["tie"], kz2["tie_diameter_mm"]), ("C6@400", 6.0))
        gz1 = self._one("F1", "GZ1")["rebar"]
        self.assertEqual((gz1["main"], gz1["stirrup"]), ("4C14", "C6@100/200(2)"))
        az1 = self._one("F1", "AZ1")["rebar"]
        self.assertEqual((az1["main"], az1["stirrup"], az1["tie"]), ("4C20+8C18", "C8@100(2)", "C6@400"))
        ybz1 = self._one("F1", "YBZ1")["rebar"]
        self.assertEqual((ybz1["main"], ybz1["tie"], ybz1["tie_layout"], ybz1["tie_spec"]["layout_factor"]),
                         ("4C22+8C20", "C6@600×600(梅花)", "梅花布置", 2.0))
        gbz1 = self._one("F1", "GBZ1")["rebar"]
        self.assertEqual((gbz1["main"], gbz1["stirrup"]), ("4C18+8C16", "C8@100/200(2)"))
        dz1 = self._one("F1", "DZ1")["rebar"]
        self.assertEqual((dz1["main"], dz1["tie"]), ("4C20+8C18", "C6@400"))
        # 屋面层 KZ1 也是角筋/B边/H边拆分
        rf = self._one("RF", "KZ1")["rebar"]
        self.assertEqual((rf["corner"], rf["b_side"], rf["h_side"], rf["main"]), ("4C22", "2C20", "2C20", "4C22+8C20"))
        # 计数口径
        cis = self.qall["summary"]["civil_summary"]
        self.assertEqual((cis["column_count"], cis["shear_wall_count"], cis["columns_with_layout_rebar"]), (84, 9, 84))
        self.assertEqual((cis["columns_with_tie"], cis["walls_with_tie"], cis["edge_members"]), (24, 9, 16))

    def test_03_wall_rebar_extracted(self):
        q1 = self._one("F1", "Q1")["rebar"]
        self.assertEqual((q1["horizontal"], q1["vertical"], q1["tie"]), ("C10@200", "C12@200", "C6@600×600(梅花)"))
        self.assertEqual((q1["tie_spacing_x_mm"], q1["tie_spacing_y_mm"], q1["tie_layout_factor"], q1["faces"]), (600.0, 600.0, 2.0, 2))
        q2 = self._one("F2", "Q2")["rebar"]
        self.assertEqual((q2["vertical"], q2["horizontal"]), ("C12@200", "C10@200"))
        self.assertIn("双向", q2["tie_layout"])
        self.assertEqual((q2["tie"], q2["tie_layout_factor"]), ("C8@600×600(双向)", 1.0))
        q5 = self._one("F1", "Q5")["rebar"]
        self.assertEqual((q5["vertical"], q5["horizontal"], q5["tie"]), ("C10@200", "C8@200", "C6@400"))
        self.assertIn("未注明", q5["tie_layout"])
        self.assertEqual(q5["tie_layout_factor"], 1.0)
        q6 = self._one("F2", "Q6")["rebar"]
        self.assertEqual((q6["tie"], q6["tie_layout_factor"]), ("C6@400×400(梅花)", 2.0))
        q9 = self._one("RF", "Q9")["rebar"]
        self.assertEqual((q9["vertical"], q9["horizontal"]), ("C10@200", "C8@200"))

    def test_04_column_quantities_manual_formula(self):
        kz2 = self._one("F1", "KZ2")
        q = self.qall["by_element"][kz2["id"]]
        # 独立手算：H=4.2m，b=h=0.6m，保护层 0.02m；C40 HRB400 三级 → laE=30d
        H, b, h, cover, kpm = 4.2, 0.6, 0.6, 0.02, lambda d: 0.00617 * d * d
        w_main1 = 4 * (H + 2 * 30 * 25 / 1000.0) * kpm(25)
        w_main2 = 8 * (H + 2 * 30 * 22 / 1000.0) * kpm(22)
        inner = 0.6 - 2 * cover
        # 箍筋 C10@100/200(4×4)：加密区每端 max(0.5, 4.2/6=0.7, 0.6)=0.7m；8根×2 + 中部13根 = 29根
        dense = max(0.5, H / 6.0, 0.6)      # = 0.7000000000000002
        n_dense = math.floor(dense / 0.1 + 1e-9) + 1
        mid_len = H - 2 * 0.7
        n_mid = max(math.ceil(mid_len / 0.2 - 1e-9) - 1, 0)
        single_st = 2 * (inner + inner) + 2 * 11.9 * 10 / 1000.0 + (4 - 2) * inner + (4 - 2) * inner
        w_st = (2 * n_dense + n_mid) * single_st * kpm(10)
        # 节点区 C12@100(4×4)：高 0.5m → 6 根
        single_j = 2 * (inner + inner) + 2 * 11.9 * 12 / 1000.0 + (4 - 2) * inner + (4 - 2) * inner
        w_j = 6 * single_j * kpm(12)
        # 拉筋 C6@400：floor(4.2/0.4)+1=11 根，单根 0.56+2×11.9d
        single_t = inner + 2 * 11.9 * 6 / 1000.0
        w_t = 11 * single_t * kpm(6)
        expect = w_main1 + w_main2 + w_st + w_j + w_t
        self.assertEqual((n_dense, n_mid), (8, 13))
        self.assertAlmostEqual(expect, 331.3378, places=3)
        self.assertAlmostEqual(q["rebar_kg"], expect, places=2)
        det = {d["item"]: d["weight_kg"] for d in q["rebar_details"]}
        self.assertAlmostEqual(det["纵筋 4C25"], round(w_main1, 3), places=2)
        self.assertAlmostEqual(det["纵筋 8C22"], round(w_main2, 3), places=2)
        self.assertAlmostEqual(det["箍筋 HRB400 d=10@100/200"], round(w_st, 3), places=2)
        self.assertAlmostEqual(det["节点区箍筋 HRB400 d=12@100"], round(w_j, 3), places=2)
        self.assertAlmostEqual(det["柱拉筋 HRB400 d=6@400"], round(w_t, 3), places=2)
        self.assertEqual(len(det), 5)
        joined = "\n".join(q["formulas"])
        self.assertIn("锚固系数=30d", joined)
        self.assertIn("4×4复合箍", joined)
        self.assertEqual(joined.count("节点区高按0.5m"), 1)
        self.assertIn("根数=floor(4.20/0.400)+1=11根", joined)
        # 全部柱/墙明细均带钢筋牌号
        for e in self.model["elements"]:
            if e["kind"] in {"column", "wall"} and self.qall["by_element"][e["id"]]["rebar_details"]:
                for d in self.qall["by_element"][e["id"]]["rebar_details"]:
                    self.assertTrue(d.get("steel_grade"), (e["id"], d))

    def test_05_wall_quantities_manual_formula(self):
        q1 = self._one("F1", "Q1")
        q = self.qall["by_element"][q1["id"]]
        L = 4.2            # A1-A2 长 4.2m
        H = 4.2
        t = 0.2
        cover = 0.02
        area = 15.54        # 4.2×4.2 − M1021 门洞 1.0×2.1 = 15.54m²
        kpm = lambda d: 0.00617 * d * d
        # 竖向 C12@200 双面：floor(4.2/0.2)+1=22 根/面×2面，单根 H+2×30d
        w_v = 22 * 2 * (H + 2 * 30 * 12 / 1000.0) * kpm(12)
        # 水平 C10@200 双面：floor(4.2/0.2)+1=22 根/面×2面，单根 L+2×30d
        w_h = 22 * 2 * (L + 2 * 30 * 10 / 1000.0) * kpm(10)
        # 拉筋 C6@600×600 梅花（系数2）：ceil(15.54/(0.6×0.6)×2)=ceil(86.333)=87 根
        n_tie = math.ceil(area / 0.36 * 2 - 1e-9)
        single_t = (t - 2 * cover) + 2 * 11.9 * 6 / 1000.0
        w_t = n_tie * single_t * kpm(6)
        expect = w_v + w_h + w_t
        self.assertAlmostEqual(q["area_m2"], area, places=3)
        self.assertEqual(n_tie, 87)
        self.assertAlmostEqual(expect, 328.5000, places=3)
        self.assertAlmostEqual(q["rebar_kg"], expect, places=2)
        det = {d["item"]: d["weight_kg"] for d in q["rebar_details"]}
        self.assertAlmostEqual(det["墙竖向分布筋 HRB400 d=12@200 双面"], round(w_v, 3), places=2)
        self.assertAlmostEqual(det["墙水平分布筋 HRB400 d=10@200 双面"], round(w_h, 3), places=2)
        self.assertAlmostEqual(det["墙拉筋 HRB400 d=6@600×600 梅花布置"], round(w_t, 3), places=2)
        self.assertEqual(q.get("tie_count"), 87)
        joined = "\n".join(q["formulas"])
        self.assertIn("根数=ceil(墙净面积15.540/(0.600×0.600)×2)=87根", joined)
        self.assertIn("单根=墙厚0.200-2×保护层0.020+2×11.9d=0.303m", joined)
        # 梅花 vs 双向：同墙 Q2 类型（二层 Q2，墙长 4.2m、层高 3.6m；作为独立对照只校验系数口径）
        q2 = self._one("F2", "Q2")
        q2q = self.qall["by_element"][q2["id"]]
        self.assertGreater(q2q.get("tie_count", 0), 0)
        self.assertTrue(any("双向" in d["item"] for d in q2q["rebar_details"]))

    def test_06_concrete_and_rebar_summaries(self):
        s = self.qall["summary"]
        cby = s["concrete_by_grade"]
        self.assertEqual(sorted(cby.keys()), ["C25", "C30", "C35", "C35 P8", "C40"])
        self.assertAlmostEqual(cby["C40"]["concrete_m3"], 82.392, places=3)
        self.assertAlmostEqual(cby["C25"]["concrete_m3"], 8.406, places=3)
        self.assertAlmostEqual(cby["C35"]["concrete_m3"], 22.084, places=3)
        self.assertAlmostEqual(cby["C30"]["concrete_m3"], 223.089, places=3)
        self.assertAlmostEqual(cby["C35 P8"]["concrete_m3"], 63.756, places=3)
        self.assertEqual((cby["C35 P8"]["grade"], cby["C35 P8"]["durability"]), ("C35", "P8"))
        self.assertEqual(cby["C35 P8"]["categories"], ["承台", "条形基础", "独立基础", "筏板基础"])
        self.assertEqual(cby["C35"]["durability"], "")
        self.assertIn("桩", cby["C35"]["categories"])
        self.assertIn("剪力墙", cby["C35"]["categories"])
        self.assertAlmostEqual(sum(b["concrete_m3"] for b in cby.values()), 399.727, places=3)
        self.assertAlmostEqual(s["totals"]["concrete_m3"], 399.727, places=3)
        self.assertAlmostEqual(s["totals"]["masonry_m3"], 67.176, places=3)
        self.assertAlmostEqual(s["totals"]["rebar_kg"], 59726.248, places=2)
        self.assertEqual(s["civil_summary"]["concrete_grades"], ["C25", "C30", "C35", "C40"])
        self.assertEqual(s["civil_summary"]["rebar_grades"], ["HRB400"])
        # 按钢筋牌号/角色
        rbg = s["rebar_by_grade"]["HRB400"]
        self.assertAlmostEqual(rbg["weight_kg"], 59726.248, places=1)   # 明细按 0.001kg 舍入，差 <0.05kg
        roles = rbg["by_role"]
        for role in ("纵筋/主筋", "箍筋", "拉筋", "分布筋"):
            self.assertGreater(roles.get(role, 0), 0, role)
        k2_items = [d["item"] for d in self.qall["by_element"]["F1-COL-06"]["rebar_details"]]
        self.assertTrue(any("节点区箍筋" in it for it in k2_items))
        self.assertTrue(any("柱拉筋" in it for it in k2_items))
        self.assertAlmostEqual(sum(roles.values()), rbg["weight_kg"], places=1)
        # 合并元数据
        meta = self.qall["meta"]
        self.assertEqual(meta["version"], "2.8.0")
        self.assertEqual(meta["civil_rules_version"], "2.8.0")
        self.assertEqual(meta["settings"]["seismic_level"], "三级")
        self.assertEqual(meta["settings"]["bar_anchor_mode"], "code_table")

    def test_07_gtj_exports_and_audit(self):
        out = self.out / "glodon"
        audit = self.res["glodon_audit"]
        self.assertTrue(audit["ok"], audit["failures"][:8])
        st = audit["stats"]
        self.assertEqual(st["gtj_components_checked"], 361)       # 结构 340? 实际 361 行（土建+建筑）
        self.assertEqual(st["gtj_civil_field_missing"], 0)
        self.assertEqual(st["gtj_column_rebar_rows"], 84)
        self.assertEqual(st["gtj_column_rebar_missing"], 0)
        self.assertEqual(st["gtj_wall_rebar_rows"], 9)
        self.assertEqual(st["gtj_wall_rebar_missing"], 0)
        self.assertEqual(st["gtj_concrete_grade_rows"], 16)
        self.assertEqual(st["gtj_concrete_grade_missing"], 0)
        self.assertTrue(st["gtj_civil_workbook_sheets_ok"])
        # gtj_components.csv 新列
        rows = list(csv.DictReader((out / "gtj_components.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(rows), 361)
        need_cols = ["专业", "构件结构子类", "混凝土种类", "混凝土强度等级", "抗渗/抗冻", "混凝土拌制", "混凝土等级依据",
                     "保护层(mm)", "角筋", "B边一侧中部筋", "H边一侧中部筋", "箍筋", "箍筋类型/肢数", "节点区箍筋",
                     "柱拉筋", "墙水平分布筋", "墙竖向分布筋", "墙拉筋", "拉筋布置方式", "纵筋牌号", "箍筋牌号"]
        for c in need_cols:
            self.assertIn(c, rows[0].keys())
        kz2r = [r for r in rows if r["楼层"] == "一层" and r["构件名称/编号"] == "KZ2"][0]
        self.assertEqual((kz2r["混凝土强度等级"], kz2r["保护层(mm)"], kz2r["角筋"], kz2r["B边一侧中部筋"], kz2r["H边一侧中部筋"]),
                         ("C40", "20", "4C25", "2C22", "2C22"))
        self.assertIn("4C25+8C22", kz2r["配筋信息"])
        self.assertEqual((kz2r["箍筋类型/肢数"], kz2r["节点区箍筋"], kz2r["柱拉筋"]), ("复合箍筋（4×4）", "C12@100(4×4)", "C6@400"))
        q1r = [r for r in rows if r["楼层"] == "一层" and r["构件名称/编号"] == "Q1"][0]
        self.assertEqual((q1r["混凝土强度等级"], q1r["墙水平分布筋"], q1r["墙竖向分布筋"], q1r["墙拉筋"], q1r["拉筋布置方式"]),
                         ("C40", "C10@200", "C12@200", "C6@600×600(梅花)", "梅花布置"))
        # 柱配筋表
        crows = list(csv.DictReader((out / "gtj_column_rebar_table.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(crows), 84)
        c = [r for r in crows if r["楼层"] == "一层" and r["柱号"] == "KZ2"][0]
        self.assertEqual((c["角筋"], c["B边一侧中部筋"], c["H边一侧中部筋"], c["纵筋汇总"]), ("4C25", "2C22", "2C22", "4C25+8C22"))
        self.assertEqual((c["箍筋"], c["箍筋类型/肢数"], c["节点区箍筋"], c["柱拉筋"]), ("C10@100/200(4×4)", "复合箍筋（4×4）", "C12@100(4×4)", "C6@400"))
        self.assertEqual((c["混凝土强度等级"], c["保护层(mm)"], c["加密区长度(m)"]), ("C40", "20", "0.7"))
        self.assertEqual((c["纵筋牌号"], c["箍筋牌号"]), ("HRB400", "HRB400"))
        self.assertGreater(float(c["钢筋合计(kg)"]), 300.0)
        # 边缘构件行带类型
        az = [r for r in crows if r["楼层"] == "一层" and r["柱号"] == "AZ1"][0]
        self.assertEqual((az["构件类别"], az["结构子类/边缘构件类型"]), ("暗柱", "非边缘暗柱"))
        ybz = [r for r in crows if r["楼层"] == "一层" and r["柱号"] == "YBZ1"][0]
        self.assertEqual((ybz["构件类别"], ybz["结构子类/边缘构件类型"], ybz["柱拉筋"]), ("暗柱", "约束边缘构件", "C6@600×600(梅花)"))
        gbz = [r for r in crows if r["楼层"] == "一层" and r["柱号"] == "GBZ1"][0]
        self.assertEqual(gbz["结构子类/边缘构件类型"], "构造边缘构件")
        dz = [r for r in crows if r["楼层"] == "一层" and r["柱号"] == "DZ1"][0]
        self.assertEqual((dz["构件类别"], dz["结构子类/边缘构件类型"]), ("端柱", "端柱"))
        # 墙配筋表
        wrows = list(csv.DictReader((out / "gtj_wall_rebar_table.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(wrows), 9)
        w = [r for r in wrows if r["楼层"] == "一层" and r["墙号"] == "Q1"][0]
        self.assertEqual((w["墙厚(mm)"], w["墙高(mm)"], w["混凝土强度等级"], w["保护层(mm)"]), ("200", "4200", "C40", "20"))
        self.assertEqual((w["水平分布筋"], w["竖向分布筋"], w["分布筋排数"]), ("C10@200", "C12@200", "2"))
        self.assertEqual((w["拉筋"], w["拉筋布置方式"], w["拉筋间距X(mm)"], w["拉筋间距Y(mm)"]), ("C6@600×600(梅花)", "梅花布置", "600.0", "600.0"))
        self.assertEqual(w["拉筋根数(估算)"], "87")
        self.assertIn("YBZ1(约束边缘构件)", w["同层边缘构件(暗柱/端柱)"])
        w2 = [r for r in wrows if r["楼层"] == "二层" and r["墙号"] == "Q2"][0]
        self.assertEqual((w2["拉筋"], w2["拉筋布置方式"]), ("C8@600×600(双向)", "矩形/双向布置"))
        w3 = [r for r in wrows if r["楼层"] == "三层" and r["墙号"] == "Q3"][0]
        self.assertEqual(w3["混凝土强度等级"], "C35")
        # 混凝土强度等级表
        grows = list(csv.DictReader((out / "gtj_concrete_grades.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(grows), 16)
        self.assertTrue(any(r["楼层范围"] == "1~2层" and r["混凝土强度等级"] == "C40" and r["构件/构件组"].startswith("墙柱") for r in grows))
        self.assertTrue(any(r["楼层范围"] == "3~4层" and r["混凝土强度等级"] == "C35" and r["构件/构件组"].startswith("墙柱") for r in grows))
        self.assertTrue(any(r["构件/构件组"] == "基础" and r["混凝土强度等级"] == "C35" and r["抗渗/抗冻"] == "P8" for r in grows))
        self.assertTrue(all(r["拌制方式"] == "预拌混凝土（商品混凝土）" for r in grows))
        # 混凝土工程量汇总按等级+抗渗拆行
        srows = list(csv.DictReader((out / "gtj_concrete_summary.csv").open(encoding="utf-8-sig")))
        self.assertEqual(len(srows), 5)
        p8 = [r for r in srows if r["混凝土强度等级"] == "C35" and r["抗渗/抗冻"] == "P8"][0]
        self.assertAlmostEqual(float(p8["混凝土量(m3)"]), 63.756, places=3)
        # 规则表 + 工作簿
        rrows = list(csv.DictReader((out / "gtj_civil_rules.csv").open(encoding="utf-8-sig")))
        self.assertGreaterEqual(len(rrows), 8)
        self.assertTrue((out / "gtj_civil_workbook.xlsx").exists())
        from openpyxl import load_workbook
        wb = load_workbook(out / "gtj_civil_workbook.xlsx", read_only=True)
        self.assertEqual(wb.sheetnames, ["GTJ混凝土强度等级表", "GTJ混凝土工程量汇总", "GTJ柱配筋表", "GTJ剪力墙配筋表", "GTJ钢筋牌号汇总", "GTJ土建规则依据"])
        wb.close()
        # 原工作簿 4 表不变
        wb2 = load_workbook(out / "glodon_workbook.xlsx", read_only=True)
        self.assertEqual(len(wb2.sheetnames), 4)
        wb2.close()

    def test_08_ifc_rebar_materials_and_psets(self):
        ifc_path = self.out / "building_model.ifc"
        self.assertTrue(ifc_path.exists())
        try:
            import ifcopenshell
            import ifcopenshell.util.element as ue
        except Exception:
            self.skipTest("ifcopenshell 未安装")
        f = ifcopenshell.open(str(ifc_path))
        self.assertEqual(f.schema, "IFC4")
        mats = {m.Name for m in f.by_type("IfcMaterial")}
        for nm in ("C25 混凝土", "C30 混凝土", "C35 混凝土", "C35 P8 混凝土", "C40 混凝土", "HRB400 钢筋"):
            self.assertIn(nm, mats)
        bars = f.by_type("IfcReinforcingBar")
        self.assertGreater(len(bars), 3000)
        # 柱/墙内部钢筋实体：按 BarRole 统计（柱箍筋/节点区/拉筋/墙分布筋/拉筋）
        roles = {}
        for b in bars:
            roles[b.PredefinedType or ""] = roles.get(b.PredefinedType or "", 0) + 1
        self.assertGreater(roles.get("MAIN", 0), 0)
        self.assertGreater(roles.get("RING", 0), 0)
        self.assertGreater(roles.get("SHEAR", 0), 0)
        self.assertGreater(roles.get("LIGATURE", 0), 0)
        # 柱 Pset
        cols = [c for c in f.by_type("IfcColumn") if c.Tag == "KZ2" and c.Name and "框架柱" in c.Name]
        self.assertTrue(cols)
        col = cols[0]
        ps = ue.get_psets(col)
        pg = ps["Pset_Glodon"]
        self.assertEqual(pg["ConcreteGrade"], "C40")
        self.assertEqual(pg["ConcreteType"], "现浇混凝土")
        self.assertEqual(pg["ConcreteMix"], "预拌混凝土（商品混凝土）")
        self.assertEqual(str(pg["ConcreteCover_mm"]), "20")
        self.assertEqual(pg["RebarLongitudinalGrade"], "HRB400")
        self.assertEqual(pg["RebarStirrupGrade"], "HRB400")
        self.assertEqual(pg["RebarTieGrade"], "HRB400")
        self.assertIn("角筋4C25", pg["RebarSummary"])
        self.assertIn("B边每侧2C22", pg["RebarSummary"])
        self.assertIn("复合箍筋（4×4）", pg["RebarSummary"])
        self.assertIn("节点区箍筋", pg["RebarSummary"])
        self.assertIn("拉筋=C6@400", pg["RebarSummary"])
        # 墙 Pset（Q1 有拉筋梅花，混凝土 C40）
        walls = [w for w in f.by_type("IfcWall") if w.Name and "Q1" in w.Name]
        self.assertTrue(walls)
        wp = ue.get_psets(walls[0])
        self.assertEqual(wp["Pset_Glodon"]["ConcreteGrade"], "C40")
        self.assertIn("梅花", wp["Pset_Glodon"]["RebarSummary"])
        # ifcopenshell EXPRESS 校验由 build_model_from_spec(strict_ifc=True) 执行
        rm = self.res["revit_manifest"]
        self.assertEqual(rm["ifc_check"]["validation_errors"], [])
        self.assertTrue(self.res["glodon_audit"]["ok"])

    def test_09_report_revit_bridge_and_guides(self):
        rep = (self.out / "report.md").read_text(encoding="utf-8")
        for kw in ("6.6 土建柱/墙内部钢筋与混凝土专项", "按混凝土强度等级汇总工程量", "| C35 | P8 |", "复合箍筋（4×4）",
                   "YBZ1", "约束边缘构件", "gtj_civil_workbook.xlsx", "22G101-1"):
            self.assertIn(kw, rep)
        self.assertNotIn("纵筋=构件长度+2×35d 锚固；", rep)  # 旧口径已更新为查表说明
        # Revit 桥接映射表新增土建列
        hd = self.out / "revit_handoff"
        rows = list(csv.DictReader((hd / "revit_type_mapping.csv").open(encoding="utf-8-sig")))
        self.assertGreater(len(rows), 0)
        for col in ("混凝土种类", "抗渗/抗冻", "保护层(mm)", "结构子类/边缘构件类型", "纵筋/箍筋/拉筋摘要"):
            self.assertIn(col, rows[0].keys())
        kr = [r for r in rows if r["图面编号"] == "KZ2" and "框架柱" in r["广联达类别"]]
        self.assertTrue(kr)
        self.assertEqual((kr[0]["混凝土种类"], kr[0]["保护层(mm)"]), ("现浇混凝土", "20"))
        self.assertIn("复合箍筋（4×4）", kr[0]["纵筋/箍筋/拉筋摘要"])
        self.assertEqual(kr[0]["材质/混凝土标号"], "reinforced_concrete / C40")
        # 指南 v2.8 章节
        rg = (hd / "revit_glodon_import_guide.md").read_text(encoding="utf-8")
        for kw in ("4.4 v2.8 土建柱/墙内部钢筋与混凝土", "ConcreteDurability", "gtj_column_rebar_table.csv",
                   "gtj_wall_rebar_table.csv", "C40 混凝土", "IfcReinforcingBar", "6.6 土建专项"):
            self.assertIn(kw, rg)
        gg = (self.out / "glodon" / "glodon_import_guide.md").read_text(encoding="utf-8")
        for kw in ("v2.8 土建柱/墙内部钢筋与混凝土专项", "识别柱大样", "节点区箍筋", "梅花", "gtj_civil_workbook.xlsx", "暗柱", "端柱"):
            self.assertIn(kw, gg)


if __name__ == "__main__":
    unittest.main()