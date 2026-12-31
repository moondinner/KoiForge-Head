"""Resolve the M0 version store for K0. No output or legacy input redirects."""
import json
from pathlib import Path
import re


def _read(path):
    if path.resolve(strict=True) != path:
        raise ValueError("素材登记文件不能通过链接读取")
    obj = json.loads(path.read_bytes())
    if not isinstance(obj, dict):
        raise ValueError("素材登记格式不正确")
    return obj


def material_root(output):
    local = output / "character-materials"
    project = output.parent
    if output.name != "output" or project.parent.name != "projects":
        return local
    registry = project.parent.parent / ".koiforge"
    links = registry / "m0-projects.json"
    if not links.exists():
        return local
    target = _read(project / ".koiforge-project.json").get("id")
    mapping = _read(links)
    if target not in mapping:
        return local
    source = mapping[target]
    projects = _read(registry / "projects.json")
    if (not isinstance(source, str) or not re.fullmatch(r"[a-f0-9]{32}", source)
            or source == target or Path(projects.get(target, "")) != project
            or not projects.get(source)):
        raise ValueError("请检查工作区中的 M0 项目登记")
    other = Path(projects[source])
    if (other.parent != project.parent or other.resolve(strict=True) != other
            or _read(other / ".koiforge-project.json").get("id") != source):
        raise ValueError("M0 必须是同一工作区内登记的独立项目")
    root = other / "output" / "character-materials"
    if root.resolve() != root:
        raise ValueError("M0 素材目录不能使用链接")
    return root
