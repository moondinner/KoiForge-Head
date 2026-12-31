"""Full-head color previews derived from a verified complete model, outside the immutable stage."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock

from PIL import Image

from .character_pilot import store


SCRIPT = Path(__file__).with_name("render_head_views.py")
ANGLES = {"front": "正面", "oblique": "斜侧", "profile": "侧面", "rear": "背面"}
_render_lock = Lock()


def _cache(result):
    root = Path(result["parameters"]).parents[3]  # output/kkm-v2
    key = store.fingerprint([result["sha256"], store.sha(SCRIPT)])
    return store.safe(root, "workbench-views", key)


def cached(result):
    """Read only a complete, verified set. Eye close-ups remain usable independently."""
    try:
        path = _cache(result)
        index = store.safe(path, "index.json")
        if not index.is_file() or index.stat().st_nlink != 1:
            return []
        meta = store.read(index)
        if meta["model"] != result["sha256"] or meta["recipe"] != path.name:
            return []
        items = []
        for key, label in ANGLES.items():
            image = store.safe(path, key + ".png")
            digest = meta["files"][key]
            if not image.is_file() or image.stat().st_nlink != 1 or store.sha(image) != digest:
                return []
            items.append((key, label, image, digest))
        return items
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _blender(settings):
    candidates = [os.getenv("BLENDER_EXE")]
    if settings.get("runtime"):
        config = Path(settings["runtime"]) / "custom_nodes/koiforge_kkm/local.json"
        if config.is_file():
            candidates.append(store.read(config).get("BLENDER_EXE"))
    candidates.append(shutil.which("blender"))
    for raw in candidates:
        if raw and Path(raw).is_absolute() and Path(raw).is_file():
            return str(raw)
    raise ValueError("找不到 Blender，请检查 KKM 运行环境中的 Blender 路径。")


def ensure(result, settings):
    """Only called with a verified KF2Output result, never a client-supplied file path."""
    with _render_lock:
        if cached(result):
            return
        model = Path(result["model"])
        if model.suffix != ".blend" or store.sha(model) != result["sha256"]:
            raise ValueError("头壳模型文件已变化，请重新核对。")
        blender = _blender(settings)
        path = _cache(result)
        path.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path) as work:
            cmd = [blender, "-b", "--factory-startup", "--disable-autoexec", str(model),
                   "--python-exit-code", "1", "-P", str(SCRIPT), "--", work]
            subprocess.run(cmd, check=True, timeout=240, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if store.sha(model) != result["sha256"] or path != _cache(result):
                raise ValueError("渲染期间模型或预览脚本已变化。")
            files = {}
            for key in ANGLES:
                png = store.safe(Path(work), key + ".png")
                with Image.open(png) as image:
                    if image.format != "PNG" or image.size != (800, 800):
                        raise ValueError("全头预览尺寸或格式不符")
                    image.verify()
                files[key] = store.sha(png)
            store.write(Path(work) / "index.json",
                        dict(model=result["sha256"], recipe=path.name, files=files))
            # Publish the index last. A failed or interrupted render cannot mix two sets.
            for name in [k + ".png" for k in ANGLES] + ["index.json"]:
                os.replace(Path(work) / name, store.safe(path, name))
