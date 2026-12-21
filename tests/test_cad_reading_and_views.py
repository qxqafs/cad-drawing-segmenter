#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cad-building-modeler v2.7.0 回归测试：块属性识图 + CAD 读取画像 + GTJ/GQI 风格视图 + 图层映射表。"""
import csv
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "cad-building-modeler" / "scripts"
if str(SKILL) not in sys.path:
    sys.path.insert(0, str(SKILL))

import ezdxf  # noqa: E402

from cad_extract import (_collect_text_items, _iter_text_entities,  # noqa: E402
                         _parse_grid_from_sheet, cad_reading_profile)
from export_dxf import export_glodon_package  # noqa: E402
from render_views import render_model_views  # noqa: E402


def _make_block_attr_doc():
    doc = ezdxf.new("R2010")
    blk = doc.blocks.new(name="KZ_TAG")
    blk.add_attdef("TAG", (0, 0))
    blk.add_attdef("SEC", (0, 0))
    msp = doc.modelspace()
    ins = msp.add_blockref("KZ_TAG", (1000, 2000), dxfattribs={"layer": "GTJ-柱"})
    ins.add_auto_attribs({"TAG": "KZ9", "SEC": "600×600"})
    gblk = doc.blocks.new(name="AXIS_TAG")
    gblk.add_attdef("NO", (0, 0))
    msp.add_text("A1", dxfattribs={"layer": "轴线", "insert": (0, 0)})
    gi = msp.add_blockref("AXIS_TAG", (5000, 2000), dxfattribs={"layer": "轴线"})
    gi.add_auto_attribs({"NO": "A2"})
    # 隐藏属性不应被采集
    hidden = msp.add_blockref("AXIS_TAG", (6000, 2000), dxfattribs={"layer": "轴线"})
    hidden.add_auto_attribs({"NO": "B9"})
    ha = list(hidden.attribs)[0]
    ha.dxf.flags = ha.dxf.flags | 1  # ATTRIB invisible flag
    return doc


class TestCadBlockAttributeReading(unittest.TestCase):
    def test_insert_attrib_texts_collected_and_normalized(self):
        doc = _make_block_attr_doc()
        items = _collect_text_items(doc)
        txts = [it["txt"] for it in items]
        self.assertIn("KZ9", txts)
        self.assertIn("600×600", txts)
        self.assertTrue(any(it["source_entity"] == "ATTRIB" for it in items))
        # 块属性位置被保留（世界坐标 mm）
        kz = [it for it in items if it["txt"] == "KZ9"][0]
        self.assertEqual((kz["x"], kz["y"]), (1000.0, 2000.0))
        self.assertNotIn("B9", txts)

    def test_grid_axis_from_block_attributes(self):
        doc = _make_block_attr_doc()
        grid = _parse_grid_from_sheet(doc.modelspace())
        self.assertIn("A1", grid)
        self.assertIn("A2", grid)
        self.assertAlmostEqual(grid["A2"][0], 5.0, places=3)  # (5000-0)/1000
        self.assertNotIn("B9", grid)

    def test_reading_profile_reports_inserts_and_attributes(self):
        doc = _make_block_attr_doc()
        prof = cad_reading_profile(doc)
        self.assertEqual(prof["inserts"], 3)
        # KZ_TAG 2 条 + AXIS A2 1 条 + 隐藏 B9 1 条 = 4 条非空属性文字
        self.assertEqual(prof["insert_attrib_texts"], 4)
        self.assertIn("GTJ-柱", prof["layers"])
        self.assertEqual(prof["entities"].get("INSERT"), 3)

    def test_entity_count_matches_collect(self):
        doc = _make_block_attr_doc()
        n_ent = len(list(_iter_text_entities(doc.modelspace())))
        # TEXT 1 条 + 非隐藏 ATTRIB 3 条（KZ9、600×600、A2）
        self.assertEqual(n_ent, 4)


class TestModelViewsAndLayerMapping(unittest.TestCase):
    def test_render_views_creates_three_images(self):
        model = {
            "meta": {"project": "视图单测"},
            "storeys": [{"id": "F1", "name": "一层", "elevation": 0.0, "height": 3.6}],
            "grids": {"x": {"A": 0.0, "B": 4.0}, "y": {"1": 0.0, "2": 4.0}},
            "elements": [
                {"id": "C1", "kind": "column", "category": "框架柱", "discipline": "structure",
                 "storey": "F1", "name": "KZ1",
                 "geometry": {"x": 0.0, "y": 0.0, "z": 0.0, "width": 0.5, "depth": 0.5, "height": 3.6}},
                {"id": "S1", "kind": "slab", "category": "现浇板", "discipline": "structure",
                 "storey": "F1", "name": "LB1",
                 "geometry": {"x": 0.0, "y": 0.0, "z": 3.6, "width": 4.0, "depth": 4.0, "thickness": 0.12}},
                {"id": "P1", "kind": "pipe", "category": "给水管道", "discipline": "mep", "system": "给水",
                 "storey": "F1", "name": "JL1",
                 "geometry": {"x1": 0.0, "y1": 0.0, "z1": 1.0, "x2": 4.0, "y2": 0.0, "z2": 1.0, "diameter_mm": 100}},
                {"id": "D1", "kind": "duct", "category": "风管", "discipline": "mep", "system": "空调风",
                 "storey": "F1", "name": "KT1",
                 "geometry": {"x1": 0.0, "y1": 2.0, "z1": 2.8, "x2": 4.0, "y2": 2.0, "z2": 2.8,
                              "width_mm": 800, "height_mm": 400}},
            ],
        }
        with tempfile.TemporaryDirectory(prefix="views_test_") as td:
            res = render_model_views(model, td)
            self.assertTrue(res["ok"], res)
            self.assertEqual(set(res["files"]), {"preview.png", "preview_gtj.png", "preview_gqi.png"})
            hashes = set()
            for fn in res["files"]:
                p = Path(td) / fn
                self.assertTrue(p.exists())
                self.assertGreater(p.stat().st_size, 15000)
                hashes.add(hashlib.sha256(p.read_bytes()).hexdigest())
            self.assertEqual(len(hashes), 3)

    def test_glodon_package_writes_layer_mapping(self):
        model_path = ROOT / "skills/cad-building-modeler/examples/complex_building_demo/model.json"
        model = json.loads(model_path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="glodon_map_test_") as td:
            info = export_glodon_package(model, td)
            self.assertTrue(info)
            mp = Path(td) / "layer_mapping.csv"
            self.assertTrue(mp.exists())
            with mp.open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertGreaterEqual(len(rows), 15)
            layers = {r["图层"] for r in rows}
            self.assertIn("GTJ-柱边线", layers)
            self.assertIn("GQI-给水 / GQI-排水 / GQI-消防 / GQI-空调水", layers)
            pkg = json.loads((Path(td) / "glodon_cad_package.json").read_text(encoding="utf-8"))
            self.assertEqual(pkg.get("layer_mapping_csv"), "layer_mapping.csv")


if __name__ == "__main__":
    unittest.main(verbosity=2)