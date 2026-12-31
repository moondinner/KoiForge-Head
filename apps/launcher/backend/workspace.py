"""Layout and project identity for local KoiForge workspaces."""
import json
import os
from pathlib import Path
import re
import tempfile


PROJECT_META = ".koiforge-project.json"
MARKER = ".koiforge/workspace.json"
INDEX = ".koiforge/projects.json"


def launcher_base() -> Path:
    return Path(os.environ["KOI_HOME"]).resolve()


def default_workspace(base: Path) -> Path:
    return base


def _within(root: Path, relative: str) -> Path:
    """Never place project files or ComfyUI's cleanup directory through a link."""
    path = root
    for part in relative.split("/"):
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"目录或文件不能是链接：{path}")
    return path


def is_v2(root: Path) -> bool:
    marker = _within(root, MARKER)
    if not marker.exists():
        return False
    metadata = json.loads(marker.read_bytes())
    if not isinstance(metadata, dict) or metadata.get("version") != 2:
        raise ValueError("无法识别工作区版本")
    return True


def initialize_empty(root: Path):
    """Only initialize a new/empty workspace. Never silently convert legacy data."""
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        return
    for folder in ("projects", "characters", "experiments", "exports", "temp/projects",
                   "temp/cache", ".koiforge"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    with (root / INDEX).open("x", encoding="utf8") as f:
        json.dump({}, f)
    with (root / MARKER).open("x", encoding="utf8") as f:
        json.dump({"version": 2}, f)


def index_path(root: Path) -> Path:
    return _within(root, INDEX if is_v2(root) else ".projects.json")


def read_index(path: Path) -> dict:
    if not path.exists():
        return {}
    items = json.loads(path.read_bytes())
    if not isinstance(items, dict) or not all(
        isinstance(val, str) and Path(val).is_absolute() for val in items.values()
    ):
        raise ValueError("此目录的项目索引格式无效")
    return items


def registration(root: Path) -> dict | None:
    """Read the stable ID also when re-registering a previously removed project."""
    root = root.resolve()
    marker = _within(root, PROJECT_META)
    if not marker.exists():
        return None
    if root.parent.name != "projects" or not is_v2(root.parents[1]):
        raise ValueError("项目不在所属工作区的 projects 目录")
    metadata = json.loads(marker.read_bytes())
    if not isinstance(metadata, dict) or not isinstance(metadata.get("id"), str) or not re.fullmatch(
        "[0-9a-f]{32}", metadata["id"]
    ):
        raise ValueError("项目唯一编号无效")
    return metadata


def v2_project(root: Path) -> dict | None:
    root = root.resolve()
    project = registration(root)
    if project is not None:
        items = read_index(index_path(root.parents[1]))
        registered = items.get(project["id"])
        if not registered or Path(registered) != root:
            raise ValueError("项目编号与工作区登记路径不一致")
    return project


def project_path(root: Path, name: str) -> Path:
    if not is_v2(root):
        return root / name
    parent = _within(root, "projects")
    parent.mkdir(exist_ok=True)
    return parent / name


def init_project(path: Path, key: str, version2: bool):
    folders = ["user/default/workflows", "input", "output"]
    if version2:
        experiment = f"P-{key}"
        archive = _within(path.parents[1], f"experiments/general/{experiment}")
        archive.mkdir(parents=True)
        for sub in ("runs", "docs"):
            (archive / sub).mkdir()
        with (archive / "experiment.json").open("x", encoding="utf8") as f:
            json.dump({"project_id": key}, f)
        with (path / PROJECT_META).open("x", encoding="utf8") as f:
            json.dump({"id": key, "domain": "general", "experiment": experiment}, f)
    else:
        folders += ["temp", "experiments", "docs"]
    for sub in folders:
        (path / sub).mkdir(parents=True)


def session_directory(path: Path) -> Path:
    root = path.resolve()
    project = v2_project(root)
    if project is None:
        return _within(root, "temp")
    parent = _within(root.parents[1], "temp/projects/" + project["id"])
    parent.mkdir(parents=True, exist_ok=True)
    # ComfyUI may remove its own temp tree. Never give it a previous run.
    return Path(tempfile.mkdtemp(dir=parent, prefix="run-"))
