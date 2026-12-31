"""Character catalogue and formal Studio registration. Never index project outputs."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import stat
from urllib.parse import urlencode

from fastapi import HTTPException, Response
from PIL import Image, ImageOps

from . import character_pilot as pilot


BASE = "/api/role-studio"
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
MAX_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 40_000_000
store = pilot.store


def _file(workspace, meta, item):
    # Only manifest entries are resolved. Never use a path supplied by the URL.
    if not isinstance(item, dict) or not isinstance(item.get("path"), str):
        raise ValueError()
    parts = item["path"].split("/")
    digest = item.get("sha256")
    if (len(parts) < 4 or parts[:2] != ["characters", meta["name"]]
            or parts[2] not in ("originals", "materials")
            or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            or type(item.get("size")) is not int):
        raise ValueError()
    file = store.safe(store.character_root(workspace), *parts[1:])
    info = file.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != item["size"]:
        raise ValueError()
    return file


def _selected_face(workspace, home, identity):
    look = pilot.looks(home, identity)[pilot.DEFAULT]
    version = pilot.active_parts(look, store.head_workspace(workspace)).get("原图")
    if not version:
        return None
    face = store.load(home, "原图", version)["files"]["face"]
    source = Path(face["source"]).relative_to(home.parents[1]).as_posix()
    return dict(path=source, size=face["size"], sha256=face["sha256"])


def _role(workspace, meta, registry):
    identity = meta["id"]
    materials, issues = [], []
    seen = set()
    for index, item in enumerate(meta["materials"], 1):
        try:
            file = _file(workspace, meta, item)
            if file in seen:
                raise ValueError()
            seen.add(file)
            preview = None
            if file.suffix.lower() in FORMATS and 0 < item["size"] <= MAX_BYTES:
                query = urlencode(dict(id=identity, path=item["path"], digest=item["sha256"]))
                preview = BASE + "/image?" + query
            kind = "original" if item["path"].split("/")[2] == "originals" else "material"
            materials.append(dict(path=item["path"], label=pilot.DISPLAY_LABELS.get(file.stem, file.name),
                                  kind=kind, bytes=item["size"], hash=item["sha256"], preview=preview))
        except (OSError, ValueError):
            issues.append(f"第 {index} 项素材缺失或登记异常，请核对原文件。")
    available = False
    faces = [m for m in materials if m["preview"] and m["kind"] == "original"
             and Path(m["path"]).stem.lower() == "face"]
    cover = faces[0]["preview"] + "&thumb=1" if len(faces) == 1 else None
    if "pilot" in meta:
        try:
            _, home, _ = pilot.locate(workspace, identity, roles=registry)
            available = True
            face = _selected_face(workspace, home, identity)
            if face:
                # New pilot photos may exist only in a version manifest.
                query = urlencode(dict(id=identity, path=face["path"], digest=face["sha256"],
                                       selected=1, thumb=1))
                cover = BASE + "/image?" + query
        except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError):
            issues.append("试点角色或所选原图校验失败，请核对 M0 项目与默认造型。")
            cover = None
    return dict(id=identity, name=meta["name"], pilot=available, materials=materials, cover=cover, issues=issues)


def overview(workspace):
    registry, issues = pilot.registry(workspace)
    return dict(roles=[_role(workspace, meta, registry) for meta in registry.values()], issues=issues)


def _image(workspace, identity, path, digest, thumb, selected=False):
    registry, _ = pilot.registry(workspace)
    meta = registry.get(identity)
    if not meta:
        raise ValueError()
    candidates = meta["materials"]
    if selected:
        _, home, _ = pilot.locate(workspace, identity, roles=registry)
        candidates = [_selected_face(workspace, home, identity)]
    matches = [m for m in candidates if isinstance(m, dict) and m.get("path") == path]
    if not matches or matches[0].get("sha256") != digest:
        raise ValueError()
    item = matches[0]
    file = _file(workspace, meta, item)
    fmt = FORMATS.get(file.suffix.lower())
    if not fmt or not 0 < item["size"] <= MAX_BYTES:
        raise ValueError()
    # Hash and return the same bytes. A file replaced after verification must not leak.
    with file.open("rb") as stream:
        data = stream.read(item["size"] + 1)
    if len(data) != item["size"] or sha256(data).hexdigest() != digest:
        raise ValueError()
    with Image.open(BytesIO(data), formats=[fmt]) as image:
        if image.width * image.height > MAX_PIXELS or getattr(image, "is_animated", False):
            raise ValueError()
        if thumb:
            image.thumbnail((720, 720))
            output = BytesIO()
            ImageOps.exif_transpose(image).save(output, "WEBP", quality=88)
            data, fmt = output.getvalue(), "WEBP"
        else:
            image.verify()
    return Response(data, media_type=Image.MIME[fmt], headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


def install(lab):
    if getattr(lab, "formal", None):
        from . import ark_settings, role_create
        ark_settings.install(lab)
        role_create.install(lab)

    @lab.app.get(BASE)
    def catalogue():
        with lab.lock:
            workspace = lab.home
        return overview(workspace)

    @lab.app.get(BASE + "/image")
    def image(id: str, path: str, digest: str, thumb: bool = False, selected: bool = False):
        with lab.lock:
            workspace = lab.home
        try:
            return _image(workspace, id, path, digest, thumb, selected)
        except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError,
                SyntaxError, Image.DecompressionBombError):
            raise HTTPException(404, "预览不可用，请刷新后核对角色和原文件。") from None
