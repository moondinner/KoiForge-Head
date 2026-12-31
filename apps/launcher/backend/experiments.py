"""Project-scoped snapshots in a central workspace or a legacy project folder."""
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field

if __package__:
    from .workspace import v2_project
else:
    from workspace import v2_project


class Record(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    workflow: str = ""
    outputs: list[str] = Field(default_factory=list, max_length=100)
    goal: str = Field(default="", max_length=5000)
    notes: str = Field(default="", max_length=20000)
    result: Literal["待验证", "可行", "部分可行", "不可行"] = "待验证"


class Document(BaseModel):
    content: str = Field(min_length=1, max_length=200000)
    revision: str


WORKFLOWS = "user/default/workflows"
BLUEPRINTS = "blueprints"
NATIVE = "@head/"


def flow_path(root, name):
    if name.startswith(NATIVE):
        return inside(root, BLUEPRINTS + "/" + name[len(NATIVE):])
    return inside(root, WORKFLOWS + "/" + name)


def flow_files(root):
    native = scan(root, BLUEPRINTS, ".json")
    for item in native:
        item["name"] = NATIVE + item["name"]
    return native + scan(root, WORKFLOWS, ".json")


ID = re.compile(r"\d{8}-\d{6}-[a-f0-9]{10}", re.ASCII)
DOMAINS = {"head", "body", "hair", "clothes", "footwear", "materials", "assembly", "general"}


def inside(root, relative):
    root = root.resolve()
    if not relative or any(x in relative for x in ("\\", ":", "\x00")):
        raise ValueError("项目相对路径无效")
    if any(part in ("", ".", "..") for part in relative.split("/")):
        raise ValueError("不能访问项目外的文件")
    path = root
    for part in relative.split("/"):
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise ValueError("不支持链接目录或文件")
    if not path.resolve().is_relative_to(root):
        raise ValueError("文件不在此项目内")
    return path


def scan(root, folder, suffix=""):
    directory = inside(root, folder)
    found = []
    for parent, dirs, files in os.walk(directory):
        base = Path(parent)
        dirs[:] = [d for d in dirs if not d.startswith(".") and not (base/d).is_junction()
                   and not (base/d).is_symlink()]
        for name in files:
            path = base / name
            if name.startswith(".") or not name.lower().endswith(suffix) or path.is_symlink():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            found.append(dict(name=path.relative_to(directory).as_posix(),
                              size=stat.st_size, time=stat.st_mtime))
    return sorted(found, key=lambda x: x["time"], reverse=True)


def _archives(root):
    """Resolve registered experiment folders. Only the first receives new runs."""
    project = v2_project(root)
    if project is None:
        return [inside(root, "experiments")]

    workspace = root.resolve().parents[1]
    domain = project.get("domain")
    extra = project.get("extra_experiments", [])
    if not isinstance(domain, str) or domain not in DOMAINS or not isinstance(extra, list):
        raise ValueError("实验分类或关联清单无效")
    names = [project.get("experiment"), *extra]
    if domain == "general" and names != ["P-" + project["id"]]:
        raise ValueError("归档目录与项目编号不一致")
    result = []
    for name in names:
        if domain != "general" and (not isinstance(name, str) or not re.fullmatch(r"EXP-[0-9]{3,}", name)):
            raise ValueError("关联实验编号无效")
        folder = inside(workspace, f"experiments/{domain}/{name}")
        owner = json.loads(inside(folder, "experiment.json").read_bytes())
        if not isinstance(owner, dict) or owner.get("project_id") != project["id"]:
            raise ValueError("实验归档不属于此项目")
        runs = inside(folder, "runs")
        if runs in result:
            raise ValueError("重复关联了同一实验")
        result.append(runs)
    return result


def archive_dir(root):
    return _archives(root)[0]


def docs_dir(root):
    return inside(archive_dir(root).parent, "docs")


def _locate(archives, key):
    if not ID.fullmatch(key):
        raise ValueError("实验编号无效")
    paths = [inside(runs, key) for runs in archives]
    existing = [p for p in paths if p.exists()]
    if len(existing) > 1:
        raise ValueError("不同实验使用了相同批次编号，无法确定归属")
    return existing[0] if existing else paths[0]


def record_dir(root, key):
    return _locate(_archives(root), key)


def _read(folder):
    file = inside(folder, "record.json")
    record = Record.model_validate_json(file.read_bytes())
    return dict(record.model_dump(), id=folder.name, time=file.stat().st_mtime)


def read_record(root, key):
    return _read(record_dir(root, key))


def catalog(root):
    entries = []
    invalid = 0
    archives = _archives(root)
    keys = {p.name for runs in archives for p in runs.glob("*") if ID.fullmatch(p.name)}
    for key in keys:
        try:
            entries.append(_read(_locate(archives, key)))
        except (ValueError, OSError):
            invalid += 1
    return dict(workflows=flow_files(root), outputs=scan(root, "output"),
                records=sorted(entries, key=lambda r:r["time"], reverse=True), invalid=invalid)


def snapshot(source, dest):
    before = source.stat()
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with source.open("rb") as src, dest.open("xb") as dst:
        while part := src.read(1024 * 1024):
            dst.write(part)
            digest.update(part)
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("文件仍在写入，请稍后重试")
    return digest.hexdigest()


def archive(root, record, nodes):
    if not record.title.strip():
        raise ValueError("请填写实验名称")
    key = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:10]
    target = record_dir(root, key)
    if target.exists():
        raise ValueError("实验批次编号重复，请重试")
    target.parent.mkdir(exist_ok=True)
    hashes = {}
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".pending-") as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir()
        if record.workflow:
            source = flow_path(root, record.workflow)
            if source.suffix.lower() != ".json":
                raise ValueError("请选择 JSON 工作流")
            hashes["workflow.json"] = snapshot(source, stage / "workflow.json")
            if not isinstance(json.loads((stage / "workflow.json").read_text("utf-8-sig")), dict):
                raise ValueError("工作流格式无效")
        for name in dict.fromkeys(record.outputs):
            src = inside(root, "output/" + name)
            hashes["output/"+name] = snapshot(src, stage / "output" / name)
        data = dict(record.model_dump(), id=key, nodes=nodes, sha256=hashes,
                    created=datetime.now(timezone.utc).isoformat())
        (stage / "record.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
        stage.rename(target)
    return key


def document(root, key, update=None):
    folder = record_dir(root, key)
    record = _read(folder)
    file = inside(folder.parent.parent, f"docs/{key}.md")
    existing = file.exists()
    content = file.read_text("utf8") if existing else ""
    revision = hashlib.sha256(content.encode()).hexdigest() if existing else ""
    if update:
        if update.revision != revision:
            raise HTTPException(409, "文档已被修改，请保留当前草稿并重新打开")
        if not update.content.strip():
            raise ValueError("文档不能为空")
        file.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=file.parent,delete=False) as tmp:
            tmp.write(update.content.encode())
        Path(tmp.name).replace(file)
        return document(root, key)
    if not existing:
        prefix = f"../{folder.parent.name}/{key}/"
        links = [f"[实验清单]({prefix}record.json)"]
        if record["workflow"]:
            links.append(f"[工作流快照]({prefix}workflow.json)")
        links.extend(f"[输出 {i}]({prefix}output/{quote(name)})" for i,name in enumerate(record["outputs"],1))
        content = (f"# {record['title']}\n\n实验编号 {key}\n\n" + " · ".join(links)
                   + f"\n\n## 研究目标\n\n{record['goal']}\n\n## 结论与范围\n\n{record['result']}"
                   + f"\n\n## 实现与观察\n\n{record['notes']}\n\n## 复现与验证\n\n"
                   + "待填写输入、模型版本、参数和复跑结果。\n\n## 已知限制\n\n待补充失败样本和适用边界。\n")
    project = root.resolve()
    base = project if folder.parent.name == "experiments" else project.parents[1]
    return dict(content=content, revision=revision, path=file.relative_to(base).as_posix())
