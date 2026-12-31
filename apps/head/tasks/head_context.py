"""One project per isolated head worker. No global external path provider."""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Project:
    inputs: Path
    outputs: Path


@dataclass(frozen=True)
class MissingInput:
    message: str


@dataclass
class Result:
    values: tuple
    preview: object = None
    text: str = ""


_current = None


def configure(root):
    global _current
    root = Path(root).resolve()
    _current = Project(root / "input", root / "output")


def project():
    if _current is None:
        raise RuntimeError("未设置头壳项目目录")
    return _current
