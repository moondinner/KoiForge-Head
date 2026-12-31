"""Regression tests for the standalone operation interface and media boundary."""
import ast
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.head.tasks import native_media as media


class NativeOperations(unittest.TestCase):
    def test_no_external_node_api(self):
        modules = {"comfy", "comfyui", "folder_paths", "nodes", "torch"}
        hooks = {"NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "INPUT_TYPES",
                 "RETURN_TYPES", "IS_CHANGED", "OUTPUT_NODE", "VALIDATE_INPUTS"}
        for folder in ("apps/head", "integrations/head", "runtime/custom_nodes"):
            for path in (ROOT / folder).rglob("*.py"):
                for node in ast.walk(ast.parse(path.read_bytes())):
                    if isinstance(node, ast.Import):
                        for item in node.names:
                            self.assertNotIn(item.name.split(".")[0], modules, path)
                    if isinstance(node, ast.ImportFrom) and not node.level:
                        self.assertNotIn(node.module.split(".")[0], modules, path)
                    if isinstance(node, (ast.Name, ast.FunctionDef, ast.Attribute)):
                        name = getattr(node, "name", getattr(node, "id", getattr(node, "attr", "")))
                        self.assertNotIn(name, hooks, path)

    def test_alpha_copy_and_save(self):
        from PIL import Image
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "in.png"
            source = Image.new("RGBA", (5, 3), (1, 128, 255, 0))
            source.putpixel((0, 0), (0, 0, 0, 255))
            source.save(path)
            images, masks = media.load(path, path.name)
            self.assertEqual(images.shape, (1, 3, 5, 3))
            self.assertEqual(masks.shape, (1, 3, 5))
            self.assertEqual(masks[0, 0, :2].tolist(), [0, 1])
            for batch, kind in ((images, "IMAGE"), (masks, "MASK")):
                media.copy_input(batch, kind).fill(0)
                self.assertEqual(batch.max(), 1)
            first, = media.save(images, root, "out", True)
            second, = media.save(images, root, "out", False)
            self.assertNotEqual(first, second)
            for output in (first, second):
                with Image.open(output) as saved:
                    self.assertEqual(saved.tobytes(), source.convert("RGB").tobytes())

    def test_frames(self):
        from PIL import Image
        with TemporaryDirectory() as folder:
            path = Path(folder) / "frames.gif"
            frames = [Image.new("RGB", (3, 2), color) for color in ("red", "blue")]
            frames[0].save(path, save_all=True, append_images=frames[1:])
            batch, mask = media.load(path, path.name)
            self.assertEqual(batch[:, 0, 0].tolist(), [[1, 0, 0], [0, 0, 1]])
            self.assertEqual(mask.shape, (2, 64, 64))
            self.assertFalse(mask.any())


if __name__ == "__main__":
    unittest.main()
