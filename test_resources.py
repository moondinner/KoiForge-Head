"""Synthetic checks for the private template cache. No actual assets needed."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import portable_resources as resources


class CacheTests(unittest.TestCase):
    def setUp(self):
        # These tests own the nine game files. Private template integrity has separate tests.
        ready = patch("private_template.ensure", return_value=True)
        ready.start()
        self.addCleanup(ready.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.local = self.root / "profile"
        self.cache = self.local / "KoiForgeHeadPortableResources/v1"
        self.src = self.root / "originals"
        for name in resources.FILES:
            path = self.src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf8")
        (self.src / "pmx/private.txt").write_text("private", encoding="utf8")
        template = self.root / "runtime/custom_nodes/koiforge_kkm/engine/cache/kk_neutral_template_v01"
        template.mkdir(parents=True)
        pins = {name:sha256(name.encode()).hexdigest() for name in resources.PMX}
        (template / "manifest.json").write_text(json.dumps({"inputs":pins}), encoding="utf8")
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.local), KK_GAME=str(self.src / "game"),
                         KK_PMX_EXPORT=str(self.src / "pmx"))
        env.start()
        self.addCleanup(env.stop)
        run = patch.object(resources.subprocess, "run")
        self.run = run.start()
        self.addCleanup(run.stop)

    def test_import_and_restart(self):
        self.assertEqual(resources.configure(self.root), self.cache)
        self.assertEqual({p.relative_to(self.cache).as_posix() for p in self.cache.rglob("*") if p.is_file()},
                         {*resources.FILES, "checksums.json"})
        with patch.object(resources.shutil, "copyfile", side_effect=AssertionError("unexpected import")):
            os.environ.pop("KK_GAME")
            os.environ.pop("KK_PMX_EXPORT")
            self.assertEqual(resources.configure(self.root), self.cache)
        self.run.assert_called_once()
        self.assertEqual(Path(os.environ["KK_GAME"]), self.cache / "game")
        self.assertEqual(Path(os.environ["KK_PMX_EXPORT"]), self.cache / "pmx")
        self.assertEqual((self.src / "pmx/private.txt").read_bytes(), b"private")

    def test_invalid_pmx_never_committed(self):
        (self.src / "pmx/model.pmx").write_bytes(b"wrong")
        with self.assertRaises(RuntimeError):
            resources.configure(self.root)
        self.assertFalse(self.cache.exists())
        self.run.assert_not_called()

    def test_slider_error_never_committed(self):
        self.run.side_effect = resources.subprocess.CalledProcessError(1, "extract")
        with self.assertRaises(RuntimeError):
            resources.configure(self.root)
        self.assertFalse(self.cache.exists())

    def test_corruption_is_not_silently_repaired(self):
        resources.configure(self.root)
        path = self.cache / resources.GAME[0]
        path.write_bytes(b"bad")
        with self.assertRaises(RuntimeError):
            resources.configure(self.root)
        self.assertEqual(path.read_bytes(), b"bad")


if __name__ == "__main__":
    unittest.main()

