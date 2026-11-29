"""Offline tests for Project Lab persistence, CAD generation and exports."""
from __future__ import annotations

import math
import re
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from actions import project_lab as action
from core import cad, confirm, gemini, project_lab as lab


class FakePlayer:
    def __init__(self):
        self.log = []
        self.content = []
        self.panels = []
        self.states = []

    def write_log(self, text):
        self.log.append(text)

    def show_content(self, title, text):
        self.content.append((title, text))

    def show_panel(self, key, title):
        self.panels.append((key, title))

    def set_state(self, state):
        self.states.append(state)


class ProjectLabFoundationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_root = lab.ROOT
        lab.set_root(self.root)
        self.player = FakePlayer()

    def tearDown(self):
        lab.set_root(self.old_root)
        self.tmp.cleanup()

    def test_project_documents_are_persistent_and_versioned(self):
        doc = lab.create("Motor assembly", "Design a small DC motor propeller assembly")
        self.assertTrue(lab.get(doc["id"]))
        self.assertEqual(doc["version"], 1)
        for section in ("overview", "brief", "plan", "parts", "files", "ideas",
                        "models", "code", "parts_list", "engineering_notes",
                        "testing_results", "version_history"):
            self.assertIn(section, doc)
        lab.update(doc["id"], "plan recorded", plan=[{"phase": "design", "task": "model"}])
        lab.append(doc["id"], "ideas", {"text": "use two blades"})
        again = lab.require(doc["id"])
        self.assertEqual(again["version"], 3)
        self.assertEqual(len(again["version_history"]), 3)
        self.assertEqual(again["plan"][0]["phase"], "design")
        self.assertEqual(again["ideas"][0]["text"], "use two blades")
        self.assertIn("p", lab.summary(again)["id"])

    def test_primitives_are_watertight_and_have_real_volume(self):
        box = cad.box(10, 20, 30)
        result = cad.validate_mesh(box)
        self.assertTrue(result["ok"], result["errors"])
        self.assertAlmostEqual(result["volume_mm3"], 6000, places=3)
        cylinder = cad.cylinder(5, 10)
        result = cad.validate_mesh(cylinder)
        self.assertTrue(result["ok"], result["errors"])
        self.assertAlmostEqual(result["volume_mm3"], math.pi * 25 * 10, delta=20)
        plate = cad.plate(20, 20, 3, [(0, 0, 4)], grid=20)
        result = cad.validate_mesh(plate)
        self.assertTrue(result["ok"], result["errors"])
        self.assertLess(result["volume_mm3"], 20 * 20 * 3)
        self.assertGreater(result["volume_mm3"], 20 * 20 * 3 - math.pi * 16 * 3)

    def test_invalid_mesh_is_refused(self):
        broken = cad.Mesh("broken", [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                          [(0, 1, 2)])
        result = cad.validate_assembly([broken])
        self.assertFalse(result["ok"])
        self.assertFalse(result["production_ready"])
        self.assertTrue(any("no enclosed volume" in e for e in result["errors"]))

    def test_motor_assembly_validates_and_has_bom(self):
        parts = cad.motor_propeller_assembly()
        check = cad.validate_assembly(parts)
        self.assertTrue(check["ok"], check["errors"])
        rows = cad.bom(parts)
        self.assertGreaterEqual(len(rows), 6)
        self.assertTrue(all(row["quantity"] >= 1 for row in rows))
        self.assertTrue(all("confirm" in row["specification"] for row in rows))

    def test_all_four_exports_are_written_and_referentially_consistent(self):
        parts = cad.motor_propeller_assembly()
        out = cad.export_all(parts, self.root / "exports", "assembly")
        self.assertEqual(set(out), {"stl", "step", "3mf", "svg"})
        stl = Path(out["stl"]).read_bytes()
        count = struct.unpack("<I", stl[80:84])[0]
        self.assertEqual(count, cad.triangle_count(parts))
        self.assertEqual(len(stl), 84 + 50 * count)
        step = Path(out["step"]).read_text(encoding="ascii")
        self.assertTrue(step.startswith("ISO-10303-21;"))
        self.assertTrue(step.rstrip().endswith("END-ISO-10303-21;"))
        self.assertIn("MANIFOLD_SOLID_BREP", step)
        self.assertIn("ADVANCED_FACE", step)
        ids = {int(m.group(1)) for m in re.finditer(r"^#(\d+)=", step, re.M)}
        refs = {int(m.group(1)) for m in re.finditer(r"#(\d+)", step)}
        self.assertTrue(refs.issubset(ids))
        with zipfile.ZipFile(out["3mf"]) as zf:
            self.assertEqual(set(zf.namelist()),
                             {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"})
            model = zf.read("3D/3dmodel.model").decode("utf-8")
            self.assertEqual(model.count("<triangle "), cad.triangle_count(parts))
        svg = Path(out["svg"]).read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("bounds=", svg)

    def test_action_creates_project_from_voice_style_request(self):
        with patch.object(gemini, "as_json", return_value=None):
            result = action.project_lab({
                "action": "create",
                "request": "Design a small DC motor propeller assembly with a mounting bracket",
            }, player=self.player)
        self.assertIn("status=done", result)
        pid = re.search(r"project_id=(\S+)", result).group(1)
        doc = lab.require(pid)
        self.assertTrue(doc["brief"]["summary"])
        self.assertEqual(len(doc["plan"]), 5)
        self.assertTrue(doc["models"])
        self.assertTrue(doc["parts_list"])
        self.assertIn("ENGINEERING", self.player.states)
        self.assertTrue(self.player.panels)

    def test_action_modify_validate_and_export_flow(self):
        with patch.object(gemini, "as_json", return_value=None):
            created = action.project_lab({
                "action": "create", "request": "Design a small motor propeller assembly",
            }, player=self.player)
        pid = re.search(r"project_id=(\S+)", created).group(1)
        with patch.object(gemini, "as_json", return_value=None):
            modified = action.project_lab({
                "action": "modify", "project_id": pid, "changes": {"blade_length": 60},
            }, player=self.player)
        self.assertIn("status=done", modified)
        model = lab.load_model(pid)
        self.assertEqual(model["spec"]["blade_length"], 60)
        checked = action.project_lab({"action": "validate", "project_id": pid},
                                     player=self.player)
        self.assertIn("ok=true", checked)
        self.assertIn("production_ready=false", checked)
        with patch.object(confirm, "pending_title", return_value=""):
            with patch.object(confirm, "request",
                              side_effect=lambda key, title, detail, run: run()):
                exported = action.project_lab({
                    "action": "export", "project_id": pid, "stem": "final",
                }, player=self.player)
        self.assertIn("status=done", exported)
        self.assertIn("formats=stl,step,3mf,svg", exported)
        for suffix in ("stl", "step", "3mf", "svg"):
            self.assertTrue((lab.EXPORTS_DIR / pid / f"final.{suffix}").exists())
        self.assertEqual(len(lab.require(pid)["testing_results"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
