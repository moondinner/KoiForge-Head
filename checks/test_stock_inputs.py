"""Check game-only onboarding without third-party plug-ins or real game data."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import head_wizard as wizard
import portable_resources as resources


class StockInputs(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.archive = self.root / "stock.zip"

    def write_package(self, files):
        with zipfile.ZipFile(self.archive, "w") as z:
            for key in files:
                z.writestr(key, key.encode())
            z.writestr("SHA256SUMS.txt", "".join(
                hashlib.sha256(k.encode()).hexdigest() + "  " + k + "\n" for k in files))

    def test_stock_zip(self):
        def check(root, local, paths):
            self.assertEqual(set(paths), {"KK_GAME"})
            base = Path(paths["KK_GAME"]).parent
            self.assertEqual({p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()},
                             set(resources.STOCK))
        self.write_package(resources.STOCK + ("unused.exe",))
        with patch.object(wizard, "import_templates", side_effect=check) as call:
            wizard.import_package(self.root, self.root, self.archive)
            call.assert_called_once()

    def test_incomplete_stock(self):
        self.write_package(resources.STOCK[:-1])
        with self.assertRaisesRegex(ValueError, "mt_eye_00"):
            wizard.import_package(self.root, self.root, self.archive)

    def test_cache_integrity(self):
        hashes = {}
        for key in resources.NATIVE:
            p = self.root/key
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(key.encode())
            hashes[key] = resources.digest(p)
        self.assertNotIn("pmx/model.pmx", hashes)
        (self.root/"checksums.json").write_text(json.dumps(hashes))
        resources.verify(self.root, hashes)
        with self.assertRaises(ValueError):
            resources.verify(self.root, dict(hashes, **{"pmx/skin.json":"bad"}))
        (self.root/"pmx/skin.json").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            resources.verify(self.root, hashes)

    def test_no_pmx_prompt(self):
        (self.root/"abdata").mkdir()
        with patch.object(wizard.private_template, "needed", return_value=True), \
             patch.object(wizard.private_template, "generate") as generate, \
             patch.object(resources, "install") as install:
            wizard.import_templates(self.root, self.root, {"KK_GAME":str(self.root)})
            self.assertIn("native_assets", generate.call_args.kwargs)
            install.assert_called_once()


if __name__ == "__main__":
    unittest.main()
