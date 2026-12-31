"""Verify the KF2Output receipt supplied by one completed KoiForge Head run."""
import json
from pathlib import Path
import re

from .character_pilot import store


CORE = {"face", "body", "bald", "mask"}
DETAILS = {"ear", "eyelidL", "eyelidR"}
IRIS = {"iris", "irisCalibration"}
NUMBER = re.compile("[0-9a-f]{16}")
DIGEST = re.compile("[0-9a-f]{64}")
PARAMETERS = "result/slider_parameters.json"
VIEWS = {
    "fit": {"front": ("正面", "result/open_front.png"), "oblique": ("斜侧", "result/open_oblique.png"),
            "profile": ("侧面", "result/open_profile.png"), "rear": ("背面", "result/open_rear.png")},
    "full": {"open": ("睁眼特写", "result/eyelid_finish/open.png"),
             "closed": ("闭眼特写", "result/eyelid_finish/closed.png")},
}


def _path(root, raw, *, receipt=False):
    """Accept only the real project tree, even for absolute paths in old cache records."""
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("头壳交付路径必须为项目内的绝对路径")
    if not path.is_relative_to(root):
        raise ValueError("头壳交付路径超出项目范围")
    return store.safe(root, *path.relative_to(root).parts)


def _file(path):
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("头壳文件缺失或含有链接 " + path.name)
    return path


def _checked(folder, stage, name, expected):
    path = _file(store.safe(folder, *name.split("/")))
    if (stage["files"][name] != expected or not path.stat().st_size or store.sha(path) != expected):
        raise ValueError("头壳阶段文件缺失或指纹变化 " + name)
    return path


def _stage(root, folder, role):
    relative = folder.relative_to(root).parts
    if len(relative) != 2 or not NUMBER.fullmatch(folder.name):
        raise ValueError("头壳阶段目录无效")
    stage = store.read(_file(store.safe(folder, "stage.json")))
    recipe = stage["recipe"]
    if (stage["id"] != store.fingerprint(recipe) or recipe["stage"] != relative[0]
            or recipe["role"] != role):
        raise ValueError("头壳阶段指纹、角色或目录不符")
    record = store.read(_checked(folder, stage, "run.json", stage["files"]["run.json"]))
    return stage, record


def _images(folder, stage, inputs):
    hashes = {}
    for slot, item in inputs.items():
        name = item["file"]
        if name not in (slot + ext for ext in (".png", ".jpg", ".jpeg", ".webp")):
            raise ValueError("头壳输入文件名与槽位不符")
        hashes[slot] = item["sha256"]
        _checked(folder, stage, name, hashes[slot])
    return hashes


def _split_mask(root, role, stage, record, actual, expected, required):
    # K0.3 fits an earless copy. Follow both check IDs from the pinned fit
    # recipe, rather than assuming that any changed mask was an ear removal.
    if stage["recipe"]["stage"] == "lids":
        earless = record["earless"]
        if earless["original_mask"] != expected["mask"]:
            raise ValueError("头壳原始分区与素材发布不符")
        raw = _path(root, earless["raw_fit"])
        stage, fit = _stage(root, raw, role)
        if (fit["geometry"]["slider_parameters.json"] != record["geometry"]["slider_parameters.json"]
                or set(fit["inputs"]) != required
                or _images(raw, stage, fit["inputs"]) != {slot: actual[slot] for slot in required}):
            raise ValueError("头壳灰模与贴图阶段参数或输入不符")
    recipe = stage["recipe"]
    if recipe["stage"] != "fit_region":
        raise ValueError("分区变化缺少 K0.3 拟合记录")
    for key, hashes in (("original", expected), ("parent", actual)):
        code = recipe[key]
        if not DIGEST.fullmatch(code):
            raise ValueError("分区预检标识无效")
        pointer = store.read(_file(store.safe(root, "check", code + ".json")))
        folder = store.safe(root, "check", pointer["folder"])
        check, data = _stage(root, folder, role)
        core = {slot: hashes[slot] for slot in required}
        if (check["id"] != code or check["recipe"]["files"] != core
                or set(data["inputs"]) != required or _images(folder, check, data["inputs"]) != core):
            raise ValueError("原始分区或去耳分区的预检记录不符")


def _verify(project, role, release, mode, manifest):
    if mode not in ("fit", "full") or not project.is_absolute() or project.resolve(strict=True) != project:
        raise ValueError("头壳项目或目标无效")
    root = store.safe(project, "output", "kkm-v2")
    path = _path(root, manifest, receipt=True)
    if path.parent != root / "deliveries" or path.suffix != ".json" or not NUMBER.fullmatch(path.stem):
        raise ValueError("请使用本次头壳输出节点的交付清单")
    info = store.read(_file(path))
    source = release["compatibility"]
    version = source["version"]
    full = mode == "full"
    if (release["schema"] != "m0-release/1" or not DIGEST.fullmatch(version)
            or source.get("folder", version[:16]) != version[:16]
            or info["schema"] != "KoiForge.kkm-head/2" or info["role"] != role
            or info["stage"] != ("lids" if full else "fit") or info["version"] != version):
        raise ValueError("头壳交付与角色、目标或 M0 发布版本不符")
    record_path = _path(root, info["record"])
    folder = record_path.parent
    if record_path.name != "run.json" or folder.parent.name not in (
            ("lids",) if full else ("fit_region", "fit", "fit_width", "fit_dual")):
        raise ValueError("头壳运行记录与目标阶段不符")
    stage, record = _stage(root, folder, role)
    slots = set(info["inputs"])
    portrait = release.get("parts", {}).get("原图", "").startswith("h")
    required = CORE - {"body"} if portrait else CORE
    if portrait and "body" in release["files"]:
        raise ValueError("头像版发布不应包含全身图")
    if (record["inputs"] != info["inputs"] or
            (full and (source.get("complete") is not True or len(slots & IRIS) != 1
                       or slots - IRIS != required | DETAILS)) or (not full and slots != required)):
        raise ValueError("头壳素材槽位缺失或与运行记录不符")
    actual = _images(folder, stage, info["inputs"])
    expected = release["files"]
    if any(actual[k] != expected[k] for k in slots - {"mask"}):
        raise ValueError("头壳输入指纹与所选发布不符")
    if actual["mask"] != expected["mask"]:
        _split_mask(root, role, stage, record, actual, expected, required)
    name = "result/eyelid_finish/head_lower_eyelids.blend" if full else "result/head_open_KK.blend"
    digest = record["model_sha256"] if full else record["geometry"]["head_open_KK.blend"]
    if info["sha256"] != digest or (full and record["model"] != name):
        raise ValueError("头壳模型与运行记录不符")
    model = _checked(folder, stage, name, digest)
    params = _checked(folder, stage, PARAMETERS, record["geometry"]["slider_parameters.json"])
    if _path(root, info["model"]) != model or _path(root, info["parameters"]) != params:
        raise ValueError("头壳文件路径与运行记录不符")
    summary = info["summary"]
    if not isinstance(summary, list) or not all(isinstance(s, str) for s in summary):
        raise ValueError("头壳交付摘要无效")
    return dict(model=str(model), manifest=str(path), parameters=str(params), sha256=digest, summary=summary)


def verify(project: Path, role: str, release: dict, mode: str, manifest: str) -> dict:
    """The caller supplies a checked release and the current job's actual node 9 receipt."""
    try:
        return _verify(project, role, release, mode, manifest)
    except (OSError, RuntimeError, AttributeError, TypeError, KeyError, json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError("头壳结果不完整，请核对交付清单、运行记录和原文件") from exc


def previews(result, mode):
    """Only enumerate known renders beside the already verified model."""
    if mode == "full":
        from .head_views import cached
        yield from cached(result)
    folder = Path(result["parameters"]).parents[1]
    files = store.read(_file(store.safe(folder, "stage.json")))["files"]
    for key, (label, name) in VIEWS[mode].items():
        if name in files and DIGEST.fullmatch(files[name]):
            image = _file(store.safe(folder, *name.split("/")))
            yield key, label, image, files[name]
