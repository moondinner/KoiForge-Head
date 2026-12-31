"""Offline GUI regression tests. Run on a Windows desktop with Tk available."""
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch
import head_wizard as wizard


class WizardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.desktop = tk.Tk()
        cls.desktop.withdraw()
        cls.addClassCleanup(cls.desktop.destroy)

    def setUp(self):
        import gc
        gc.collect()  # Release prior Tk variables on the UI thread.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.local = Path(tmp.name)
        self.ark = Mock(TARGET=wizard.TARGET)
        self.ark.read.return_value = None
        self.win = tk.Toplevel(self.desktop)
        self.win.withdraw()
        self.addCleanup(self.dispose)
        pending = patch.object(wizard.private_template,"needed",return_value=True)
        pending.start()
        self.addCleanup(pending.stop)
        checker = patch.object(wizard, "check_environment", return_value="OK")
        self.check = checker.start()
        self.addCleanup(checker.stop)
        self.ui = wizard.Wizard(self.win, self.local, self.local, {}, self.ark)
        self.wait()

    def dispose(self):
        if not self.ui.done:
            self.win.destroy()

    def wait(self):
        end = time.monotonic() + 5
        while self.ui.busy and time.monotonic() < end:
            self.win.update()
            time.sleep(.01)
        self.assertFalse(self.ui.busy)

    def test_zip_dialog(self):
        self.ui.templates()
        with patch.object(wizard.filedialog, "askopenfilename", return_value=""):
            self.ui.choose_package()
            self.assertFalse(self.ui.busy)
        with patch.object(wizard.filedialog, "askopenfilename", return_value="package.zip"), \
             patch.object(wizard, "import_package", side_effect=[ValueError("校验失败"), self.local]) as load:
            self.ui.choose_package()
            self.wait()
            self.assertIn("校验失败", self.ui.status["text"])
            self.ui.choose_package()
            self.wait()
            self.assertEqual(self.ui.step, 2)
            self.assertEqual(load.call_count, 2)

    def test_invalid_package(self):
        package = self.local / "test.zip"
        package.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "无法读取"):
            wizard.import_package(self.local, self.local, package)
        with wizard.zipfile.ZipFile(package, "w") as z:
            z.writestr("../unsafe", b"")
        with self.assertRaisesRegex(ValueError, "缺少"):
            wizard.import_package(self.local, self.local, package)
        with wizard.zipfile.ZipFile(package, "w") as z:
            for name in (*wizard.resources.FILES, "game/abdata/chara/bo_head_50.unity3d",
                         "pmx/KK_BlendShapeInfo.json", "pmx/KK_ChaFileCustomFace.json", "SHA256SUMS.txt"):
                z.writestr(name, b"")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            wizard.import_package(self.local, self.local, package)

    def test_retry_and_skip(self):
        self.check.side_effect = ValueError("端口占用")
        self.ui.environment()
        self.wait()
        self.assertIn("端口占用", self.ui.status["text"])
        self.check.side_effect = None
        self.ui.environment()
        self.wait()
        self.ui.templates()
        for v in self.ui.paths.values():
            v.set("")
        self.ui.load()
        self.wait()
        self.assertEqual(self.ui.step, 1)
        self.assertIn("请选择", self.ui.status["text"])
        with patch.object(wizard, "import_templates", return_value=self.local):
            self.ui.load()
            self.wait()
        self.assertEqual(self.ui.step, 2)
        self.ui.finish()
        self.ark.save.assert_not_called()

    def test_prevent_accidental_replacement(self):
        self.ark.read.return_value = "mock-existing"
        self.ui.credentials()
        self.assertEqual(self.ui.key.get(), "")
        self.assertTrue(self.ui.key["show"])
        self.ui.key.insert(0, "fake-value")
        with patch.object(wizard.messagebox, "askyesno", return_value=False):
            self.ui.save()
        self.ark.save.assert_not_called()
        self.assertFalse(self.ui.done)

    def test_invalid_and_unavailable(self):
        self.ui.credentials()
        self.ark.valid.return_value = False
        self.ui.save()
        self.ark.save.assert_not_called()
        self.ark.valid.return_value = True
        self.ui.key.insert(0, "mock-value")
        self.ark.save.side_effect = OSError("mock-value")
        self.ui.save()
        self.assertNotIn("mock-value", self.ui.status["text"])
        self.assertFalse(self.ui.done)
        self.ark.save.side_effect = None
        self.ui.save()
        self.assertTrue(self.ui.done)

    def test_wrong_target_never_reads(self):
        self.ark.TARGET = "unrelated"
        self.ui.credentials()
        self.ark.read.assert_not_called()
        self.ark.save.assert_not_called()

    def test_repeat_or_reopen(self):
        cache = self.local / "KoiForgeHeadPortableResources"
        (cache / "v1").mkdir(parents=True)
        (cache / "v1/checksums.json").touch()
        self.assertTrue(wizard.required(self.local))
        (cache / "setup-v1.done").touch()
        self.assertFalse(wizard.required(self.local))
        self.assertTrue(wizard.required(self.local, force=True))


if __name__ == "__main__":
    unittest.main()
