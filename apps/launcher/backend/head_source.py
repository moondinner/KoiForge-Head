"""Resolve fixed head inputs and K0's registered M0 archive without writing either."""
from pathlib import Path
import re

from PIL import Image

from integrations.head.m0_source import material_root
from . import character_pilot as pilot

store = pilot.store
BLUEPRINT = "01 KKM 原生头部/K0.3 实测下颌 · 上睫毛贴合.json"
PARTS = ("原图", "光头分区", "五官")
CORE = ("face", "body", "bald", "mask")
DETAIL = ("iris", "irisCalibration", "ear", "eyelidL", "eyelidR")
PARENTS = {
    "bald": ("face",), "mask": ("bald",), "iris": ("bald",), "irisCalibration": ("bald",),
    **{key: ("face", "bald", "mask") for key in ("ear", "eyelidL", "eyelidR")},
}


def head_project(lib):
    """Resolve by registered project identity, never a project display name."""
    root = lib.project.parents[1]
    try:
        links = store.read(store.safe(root, ".koiforge", "m0-projects.json"))
        projects = store.read(store.safe(root, ".koiforge", "projects.json"))
        if store.registered_project(root, lib.project) != lib.key:
            raise ValueError("角色素材项目已变化，请刷新工作台")
        expected = store.safe(lib.project, "output", "character-materials")
        matches = []
        for key, source in links.items():
            if source != lib.key or key == source or not re.fullmatch("[a-f0-9]{32}", key):
                continue
            project = Path(projects.get(key, ""))
            if not project.name or project != store.safe(root, "projects", project.name):
                continue
            if not store.safe(project, "blueprints", *BLUEPRINT.split("/")).is_file():
                continue
            if (store.registered_project(root, project) == key
                    and material_root(store.safe(project, "output")) == expected):
                matches.append((key, project))
    except (OSError, TypeError, RuntimeError) as exc:
        raise ValueError("请核对当前工作区的头壳项目与 M0 项目映射") from exc
    if len(matches) != 1:
        raise ValueError("未找到唯一的头壳项目，请核对 M0 项目映射和 K0.3 蓝图")
    return matches[0]


def selected(lib):
    """Use only the adopted head modules verified by the current pilot Library."""
    chosen = {}
    for name in PARTS:
        if name not in lib.parts:
            if name == "五官":
                continue
            raise ValueError("请先在素材准备中采用" + name)
        item = lib.selected.get(name)
        if (not item or item.get("version") != lib.parts[name] or item.get("part") != name
                or item.get("character_id") != lib.identity or item.get("role") != lib.role):
            raise ValueError(f"已采用的{name} {lib.parts[name]} 损坏或缺失，请重新核对")
        chosen[name] = item
    try:
        pilot.rules.check(chosen)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("已采用的头部素材记录损坏，请核对版本及依赖") from exc
    return chosen


def _check_archive(lib, chosen, record):
    compatibility = record["compatibility"]
    version = compatibility["version"]
    short = compatibility["folder"]
    if not re.fullmatch("[a-f0-9]{64}", version) or version[:16] != short:
        raise ValueError("K0 兼容版本与目录不匹配")
    folder = store.safe(lib.project, "output", "character-materials", lib.role, short)
    data = store.read(store.safe(folder, "manifest.json"))
    if (data.pop("version", None) != version or store.fingerprint(data) != version
            or data.get("schema") != "KoiForge.character-materials/1" or data.get("role") != lib.role
            or data.get("pair") != chosen["原图"]["pair"]):
        raise ValueError("M0 兼容清单或原图配对已变化")
    files = data["files"]
    if {k: f["sha256"] for k, f in files.items()} != record["files"]:
        raise ValueError("兼容清单与发布文件指纹不一致")

    # Merge drops incidental historical features carried by a head snapshot.
    # K0 must see only the actual output slots of the selected modules.
    expected = {}
    portrait = lib.head_only and chosen["原图"]["version"].startswith("h")
    for slot in CORE + DETAIL:
        module = chosen.get(store.owner(slot))
        if module is None or slot not in module["outputs"]:
            if slot in files or (slot in CORE and not (portrait and slot == "body")):
                raise ValueError("发布中存在未采用或缺失的头部素材 " + slot)
            continue
        original = module["files"][slot]
        item = files[slot]
        parents = item["parents"]
        if (item["sha256"] != original["sha256"] or parents != original["parents"]
                or any(k not in parents for k in PARENTS.get(slot, ()))
                or any(files[k]["sha256"] != digest for k, digest in parents.items())):
            raise ValueError("头部素材或上游发生变化 " + slot)
        ext = Path(item["file"]).suffix
        if ext not in (".png", ".webp", ".jpg", ".jpeg") or item["file"] != "assets/" + slot + ext:
            raise ValueError("头部素材路径无效 " + slot)
        path = store.safe(folder, "assets", slot + ext)
        if path.stat().st_size > 16 * 1024 * 1024 or store.sha(path) != item["sha256"]:
            raise ValueError("头部素材超过 16 MiB 或指纹不符 " + slot)
        with Image.open(path, formats=["PNG", "WEBP", "JPEG"]) as image:
            image.verify()
        expected[slot] = item["sha256"]
    complete = (bool({"iris", "irisCalibration"} & expected.keys())
                and {"ear", "eyelidL", "eyelidR"} <= expected.keys())
    head = "CM-" + lib.role + "-" + store.fingerprint(expected)[:12]
    if (complete != ("五官" in chosen) or data.get("head_folder") != head or compatibility.get("head") != head
            or data.get("head_complete") is not complete or compatibility.get("complete") is not complete):
        raise ValueError("头部交接标识或五官齐备状态不匹配")


def find_release(lib, chosen, release_id=None):
    """Recover the exact selection, even if 09 published additional unrelated modules."""
    pins = {part: info["version"] for part, info in chosen.items()}
    current = selected(lib)
    if (current.keys() != chosen.keys()
            or any(current[k]["digest"] != item["digest"] for k, item in chosen.items())):
        raise ValueError("当前采用的头部版本已变化，请刷新后重试")
    try:
        workspace = lib.project.parents[1]
        releases = pilot.releases(lib.home, lib.identity, workspace)
        for row in sorted(releases, key=lambda r: r["created"], reverse=True):
            if release_id is not None and release_id != row["id"]:
                continue
            if row["look"] != lib.look["name"] or {k: v for k, v in row["parts"].items() if k in PARTS} != pins:
                continue
            root = store.release_root(lib.home, lib.identity, workspace)
            path = store.safe(root, row["id"], "release.json")
            record = store.read(path)
            digest = store.fingerprint({k: v for k, v in record.items() if k not in ("created", "id", "digest")})
            if (record.get("schema") != "m0-release/1" or record.get("character_id") != lib.identity
                    or record.get("project_id") != lib.key or record.get("digest") != digest
                    or record.get("id") != digest[:16] or any(record.get(k) != v for k, v in row.items())
                    or record["versions"].keys() != record["parts"].keys()
                    or any(k not in pilot.PARTS or not (store.HEAD_VERSION if lib.head_only else store.VERSION).fullmatch(v)
                           for k, v in record["parts"].items())
                    or any(record["versions"][name] != dict(id=info["version_id"], digest=info["digest"])
                           for name, info in chosen.items())):
                raise ValueError("发布记录与已采用的头部版本不一致")
            _check_archive(lib, chosen, record)
            return record
    except (OSError, KeyError, TypeError, AttributeError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("头部发布或兼容素材缺失、损坏，请核对原文件") from exc
    return None
