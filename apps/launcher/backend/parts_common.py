"""Common guards for the workbench's local production adapters."""
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from . import character_pilot as pilot

store = pilot.store


def _relative(name):
    p = Path(name)
    if not p.parts or p.anchor or ".." in p.parts or ":" in str(name):
        raise ValueError("请使用项目内的相对路径")
    return p.parts


def project(lib, package, blueprint):
    workspace = lib.home.parents[1]
    if store.registered_project(workspace, lib.project) != lib.key:
        raise ValueError("角色素材项目已变化，请刷新")
    projects = store.read(store.safe(workspace, ".koiforge", "projects.json"))
    matches = []
    for key, folder in projects.items():
        if key == lib.key or not re.fullmatch("[a-f0-9]{32}", key) or not isinstance(folder, str):
            continue
        root = Path(folder)
        if not root.name or root != store.safe(workspace, "projects", root.name):
            continue
        if not store.safe(root, "blueprints", *_relative(blueprint)).is_file():
            continue
        config = store.safe(root, ".koiforge-nodes.json")
        if not config.is_file():
            continue
        packages = json.loads(config.read_bytes())
        if isinstance(packages, list) and package in packages and store.registered_project(workspace, root) == key:
            matches.append((key, root))
    if len(matches) != 1:
        raise ValueError(f"找不到唯一的制作项目，请核对 {package} 和 {blueprint}")
    return matches[0]


def chosen(lib, parts):
    selected = {}
    for name in parts:
        if name not in lib.parts:
            raise ValueError("请先在素材准备中采用" + name)
        item = lib.selected.get(name)
        if (not item or item["version"] != lib.parts[name] or item["part"] != name
                or item["character_id"] != lib.identity or item["role"] != lib.role):
            raise ValueError("已采用的" + name + "版本不可用，请重新核对")
        selected[name] = item
    pilot.rules.check(selected)
    return selected


def checked(path, digest):
    if (not path.is_file() or path.stat().st_nlink != 1 or not path.stat().st_size
            or store.sha(path) != digest):
        raise ValueError("文件缺失、指纹变化或存在链接 " + path.name)
    return path


def copy_input(project, source, relative, digest):
    """Install a private copy atomically. Never write through an existing file."""
    parts = _relative(relative)
    path = store.safe(project, "input", *parts)
    if not path.exists():
        source = Path(source)
        if not source.is_absolute() or source.resolve(strict=True) != source or store.sha(source) != digest:
            raise ValueError("素材来源或指纹发生变化，请刷新")
        path.parent.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            local = Path(tmp) / "input"
            shutil.copyfile(source, local)
            checked(local, digest)
            try:
                os.link(local, path)
            except FileExistsError:
                pass
    return checked(store.safe(project, "input", *parts), digest)
