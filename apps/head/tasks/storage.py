"""Native files never share Comfy's workflow directory or replace an existing original."""
import json
import os
from pathlib import Path
import tempfile

from fastapi import HTTPException

from .flows import MAX_BYTES, convert, digest, validate

IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def check_name(name):
    if (not name.lower().endswith(".json") or len(name) > 280
            or any(not part or part in (".", "..") or part.startswith(".") or part.rstrip(" .") != part
                   or Path(part).is_reserved() or any(s in part for s in '\\:*?"<>|\x00')
                   for part in name.split("/"))):
        raise ValueError("请使用有效的工作流名称")


def files(root, exp):
    result = {}
    for f in exp.flow_files(root):
        name = f["name"]
        native = name.startswith(exp.NATIVE)
        if native:
            name = name[len(exp.NATIVE):]
        entry = result.setdefault(name, {"name": name})
        entry["native" if native else "original"] = f["time"]
    return sorted(result.values(), key=lambda item: item["name"].casefold())


def images(root, exp):
    return sorted(i["name"] for i in exp.scan(root, "input") if Path(i["name"]).suffix.lower() in IMAGES)


def read(root, exp, name, catalog, original=False):
    check_name(name)
    path = exp.flow_path(root, exp.NATIVE + name)
    native = not original and path.is_file()
    if not native:
        path = exp.flow_path(root, name)
    if not path.is_file():
        raise HTTPException(404, "找不到工作流")
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("工作流文件超过 8 MiB")
    raw = path.read_bytes()
    bp = convert(raw, name, catalog)
    return dict(blueprint=bp, revision=digest(raw) if native else None, name=name)


def save(root, exp, name, bp, catalog, revision=None):
    check_name(name)
    validate(bp, catalog)
    bp = dict(bp, name=name[:-5])
    raw = (json.dumps(bp, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("工作流超过 8 MiB")
    path = exp.flow_path(root, exp.NATIVE + name)
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.exists():
        if not revision or path.stat().st_size > MAX_BYTES or digest(path.read_bytes()) != revision:
            raise HTTPException(409, "工作流已存在或被其他窗口修改，请另存为新名称或重新打开")
    elif revision:
        raise HTTPException(409, "工作流已移动，请另存为新名称")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
    pending = Path(tmp.name)
    try:
        if revision:
            pending.replace(path)
        elif os.name == "nt":
            pending.rename(path)  # refuse a concurrent creator on Windows
        else:
            os.link(pending, path)
    except FileExistsError:
        raise HTTPException(409, "工作流已存在") from None
    finally:
        pending.unlink(missing_ok=True)
    return {"revision": digest(raw), "name": name}
