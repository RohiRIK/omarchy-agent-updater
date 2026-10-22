#!/usr/bin/env python3
"""Manifest and shell contract checks.

A malformed manifest is a silent no-op on the bar rather than an error, so
these checks exist to fail loudly instead.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def manifest():
    return json.loads((ROOT / "manifest.json").read_text())


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.m = manifest()

    def test_schema_version_is_1(self):
        self.assertEqual(self.m["schemaVersion"], 1)

    def test_id_is_stable(self):
        # The checkout directory is the repo name, which differs from the
        # plugin id, so pin the id itself rather than the folder name.
        self.assertEqual(self.m["id"], "rohirik.agent-updater")

    def test_required_string_fields_are_present(self):
        for field in ("name", "version", "author", "license", "description"):
            with self.subTest(field=field):
                self.assertIsInstance(self.m.get(field), str)
                self.assertTrue(self.m[field].strip())

    def test_declares_a_bar_widget(self):
        self.assertIn("bar-widget", self.m["kinds"])

    def test_activation_is_on_demand(self):
        # The widget polls mise; it must not run until it is enabled.
        self.assertEqual(self.m["activation"], "on-demand")

    def test_entry_point_file_exists(self):
        entry = self.m["entryPoints"]["barWidget"]
        self.assertTrue((ROOT / entry).is_file(), f"entry point {entry} is missing")

    def test_bar_widget_metadata_and_section_are_valid(self):
        bw = self.m["barWidget"]
        for field in ("displayName", "description", "category"):
            self.assertIn(field, bw)
        self.assertFalse(bw["allowMultiple"])
        self.assertIn(bw["defaultSection"], ("left", "center", "right"))

    def test_every_schema_key_has_a_matching_default(self):
        defaults = self.m["barWidget"]["defaults"]
        for entry in self.m["barWidget"]["schema"]:
            with self.subTest(key=entry["key"]):
                self.assertIn(entry["key"], defaults)
                self.assertEqual(entry["defaultValue"], defaults[entry["key"]])

    def test_numeric_defaults_stay_inside_their_bounds(self):
        for entry in self.m["barWidget"]["schema"]:
            if entry["type"] != "integer":
                continue
            with self.subTest(key=entry["key"]):
                self.assertGreaterEqual(entry["defaultValue"], entry["min"])
                self.assertLessEqual(entry["defaultValue"], entry["max"])

    def test_the_check_interval_has_a_floor(self):
        entry = next(e for e in self.m["barWidget"]["schema"]
                     if e["key"] == "checkIntervalSec")
        self.assertGreaterEqual(entry["min"], 300)

    def test_the_agent_list_is_a_comma_separated_string(self):
        value = self.m["barWidget"]["defaults"]["agents"]
        self.assertIsInstance(value, str)
        names = [part.strip() for part in value.split(",") if part.strip()]
        self.assertTrue(names)
        self.assertEqual(len(names), len(set(names)))

    def test_files_the_panel_and_marketplace_need_are_present(self):
        for name in ("Panel.qml", "backend.py", "README.md", "LICENSE", "preview.png"):
            with self.subTest(file=name):
                path = ROOT / name
                self.assertTrue(path.is_file(), f"{name} is missing")
                self.assertGreater(path.stat().st_size, 0, f"{name} is empty")

    def test_preview_is_a_png(self):
        self.assertEqual((ROOT / "preview.png").read_bytes()[:8],
                         b"\x89PNG\r\n\x1a\n")


class PanelContractTests(unittest.TestCase):
    def setUp(self):
        self.panel = (ROOT / "Panel.qml").read_text()
        self.m = manifest()

    def test_panel_identifies_the_plugin(self):
        self.assertIn(f'moduleName: "{self.m["id"]}"', self.panel)
        self.assertIn(f'ipcTarget: "{self.m["id"]}"', self.panel)

    def test_panel_runs_the_bundled_backend(self):
        self.assertIn('Qt.resolvedUrl("backend.py")', self.panel)
        self.assertIn('"python3"', self.panel)

    def test_panel_settings_exist_in_the_manifest(self):
        keys = set(re.findall(r'setting\("([^"]+)"', self.panel))
        self.assertTrue(keys)
        declared = {entry["key"] for entry in self.m["barWidget"]["schema"]}
        self.assertEqual(keys - declared, set(),
                         f"Panel.qml reads undeclared settings: {sorted(keys - declared)}")

    def test_every_panel_setting_also_has_a_default(self):
        defaulted = set(self.m["barWidget"]["defaults"])
        keys = set(re.findall(r'setting\("([^"]+)"', self.panel))
        self.assertEqual(keys - defaulted, set(),
                         f"Panel.qml reads settings without defaults: {sorted(keys - defaulted)}")


class SchemaTests(unittest.TestCase):
    def test_omarchy_plugin_validate_passes(self):
        if shutil.which("omarchy") is None:
            self.skipTest("Omarchy is not installed")
        p = subprocess.run(["omarchy", "plugin", "validate", str(ROOT)],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0,
                         "omarchy-plugin-validate failed:\n" + p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
