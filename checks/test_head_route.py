"""Run with the portable workbench Python. No models, services or API keys required."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.launcher.backend import head_studio as studio
from portable_engine import templates


class HeadRouteTests(unittest.TestCase):
    def test_single_and_combined_inputs_use_the_same_region_fit(self):
        catalog = dict(templates(False))
        original = deepcopy(catalog)
        for files in ({}, {"comboSettings": "present"}):
            chosen = {"光头分区": {"files": files}}
            name = studio._template(chosen)
            self.assertEqual(name, studio.head_source.BLUEPRINT)
            self.assertIn("K0.3", studio._route(chosen))
            for mode, count in (("read", 1), ("fit", 5), ("full", 11)):
                with self.subTest(files=files, mode=mode):
                    release = {"compatibility": {"complete": True, "folder": "0123456789abcdef"}}
                    patch = studio._patch(SimpleNamespace(role="test"), release, mode)
                    graph = studio.scoped_graph(catalog[name], mode, patch, name == studio.NATIVE)
                    operations = {node["type"] for node in graph["nodes"]}
                    self.assertEqual(len(graph["nodes"]), count)
                    if mode != "read":
                        self.assertTrue({"KFEarlessCheck", "KFRegionFit"} <= operations)
                    if mode == "full":
                        self.assertTrue({"KFRegionColor", "KFRegionTexture", "KF2Lids"} <= operations)
        self.assertEqual(catalog, original)
        self.assertIn(studio.NATIVE, catalog)

    def test_missing_earless_branch_cannot_fall_back(self):
        bp = dict(templates(False))[studio.head_source.BLUEPRINT]
        bp["links"] = [link for link in bp["links"] if link["from"]["node"] != "16"]
        patch = {"1": {"selection": "test", "role_name": "test"}}
        with self.assertRaises(ValueError):
            studio.scoped_graph(bp, "full", patch)


if __name__ == "__main__":
    unittest.main()
