"""Create a complete Studio role in private staging, then expose it with one rename."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PureWindowsPath
import re
from tempfile import TemporaryDirectory
from unicodedata import normalize
from uuid import uuid4

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from tools.character_assets import PARTS
from . import character_pilot as pilot, material_studio as material

store = pilot.store
RESERVED = {"_drafts", "_objects", "_requests"}


def _name(value):
    name = normalize("NFC", value.strip())
    if not re.fullmatch(r"[\w一-鿿（）() -]{1,48}", name):
        raise HTTPException(400, "请输入 1 至 48 个字符，可用文字、数字、空格、括号、下划线和短横线。")
    if name.casefold() in RESERVED or PureWindowsPath(name).is_reserved():
        raise HTTPException(400, "该名称为系统保留名称，请换一个角色名。")
    return name


def _create(workspace, name, images):
    project = store.safe(workspace, "projects", pilot.PROJECT)
    key = store.registered_project(workspace, project)
    root = store.character_root(workspace)
    root.mkdir(exist_ok=True)
    target = store.safe(root, name)
    if target.exists() or any(normalize("NFC", p.name).casefold() == name.casefold() for p in root.iterdir()):
        raise HTTPException(409, "角色名已存在，请换一个名称或打开已有角色。")

    identity = uuid4().hex
    link = dict(schema=store.PILOT, project_id=key)
    meta = dict(id=identity, name=name, created=datetime.now(timezone.utc).isoformat(),
                materials=[], pilot=link)
    # Keep unfinished roles outside the catalogue, on the same volume as the destination.
    with TemporaryDirectory(dir=store.safe(workspace, ".koiforge"), prefix="new-") as tmp:
        home = Path(tmp) / name
        home.mkdir()
        for folder in ("originals", "materials", "assemblies", *PARTS):
            (home / folder).mkdir()
        files = {}
        for slot, raw in images.items():
            try:
                ext = material.image_extension("00", pilot.DISPLAY_LABELS[slot], raw)
            except ValueError as exc:
                raise HTTPException(400, pilot.DISPLAY_LABELS[slot] + " · " + str(exc)) from None
            digest = sha256(raw).hexdigest()
            if any(item["sha256"] == digest for item in files.values()):
                raise HTTPException(400, "头像与全身 T-Pose 不能使用同一张图。")
            relative = Path("originals", "imports", digest, slot + "." + ext)
            file = home / relative
            file.parent.mkdir(parents=True)
            file.write_bytes(raw)
            files[slot] = dict(source=str(file), sha256=digest, method="新建角色上传", parents={})
            meta["materials"].append(dict(path=(target / relative).relative_to(root.parent).as_posix(),
                                          size=len(raw), sha256=digest))
        if len(files) == 1:
            link["initial_slot"] = next(iter(files))
        store.write(home / "character.json", meta)
        pilot.save_look(home, pilot.looks(home, identity)[pilot.DEFAULT])
        portrait = store.head_workspace(workspace) and files.keys() == {"face"}
        if len(files) == 2 or portrait:
            version = "h001" if portrait else "v001"
            pair = store.original_key(name, files, portrait=portrait)
            info = dict(role=name, part="原图", pair=pair, files=files, tasks={}, notes=[])
            store.store_version(home, info, version, {})
            store.load(home, "原图", version)
        store.character(home)
        pilot.looks(home, identity)
        home.rename(target)
    return dict(id=identity, name=name, look=pilot.DEFAULT)


def install(lab):
    @lab.app.post("/api/role-studio/create")
    async def create(request: Request, name: str, faceBytes: int = 0):
        # A single binary body contains the optional face followed by the optional body.
        # No temporary upload URLs or client-provided paths are needed.
        name = _name(name)
        if faceBytes < 0:
            raise HTTPException(400, "请重新选择头像。")
        if faceBytes > material.LIMIT:
            raise HTTPException(413, "单张图片不能超过 16 MiB。")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > faceBytes + material.LIMIT:
                raise HTTPException(413, "单张图片不能超过 16 MiB。")
            data.extend(chunk)
        if faceBytes > len(data):
            raise HTTPException(400, "头像上传不完整，请重试。")
        images = {}
        if faceBytes:
            images["face"] = data[:faceBytes]
        if len(data) > faceBytes:
            images["body"] = data[faceBytes:]

        def commit():
            with lab.lock:
                try:
                    return _create(lab.home, name, images)
                except FileExistsError:
                    raise HTTPException(409, "角色名已存在，请换一个名称。") from None
                except (OSError, ValueError, KeyError, TypeError):
                    raise HTTPException(400, "未能创建角色，请核对正式工作区、M0 项目和图片文件。") from None
        return await run_in_threadpool(commit)
