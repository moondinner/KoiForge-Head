"""M0 pilot storage. Shared by the launcher, node package and offline importer."""
import hashlib
import json
import mimetypes
import os
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import uuid4


PARTS = ("原图", "光头分区", "五官", "身体", "头发", "上装", "下装", "鞋袜")
VERSION = re.compile(r"v[0-9]{3,}")
# Older Studio releases enumerate v* only. Portrait modules live beside them
# in the same protected library, with independent numbering and selection.
HEAD_VERSION = re.compile(r"[hv][0-9]{3,}")
PILOT = "m0-pilot/1"
SCHEMA = "character-module/1"


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def safe(base, *parts):
    """Only literal path components, without symlinks or Windows junctions."""
    path = base
    for part in parts:
        if (not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                or re.search(r'[<>:"/\\|?*\x00-\x1f]', part)):
            raise ValueError("无效的素材路径")
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError(f"素材库不支持链接 {path}")
    return path


def read(path):
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f"清单格式错误 {path}")
    return value


def write(path, value):
    with path.open("x", encoding="utf8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def head_workspace(workspace):
    """The head server and its local workers opt in for one physical project root."""
    root = os.environ.get("KOIFORGE_HEAD_HOME")
    return bool(root and Path(root) == workspace)


def character_root(workspace):
    if not head_workspace(workspace):
        return safe(workspace, "characters")
    root = Path(os.environ.get("KOIFORGE_HEAD_CHARACTERS", ""))
    if (not workspace.is_absolute() or workspace.resolve(strict=True) != workspace
            or not root.is_absolute() or root.name != "characters" or not root.is_dir()
            or root.resolve(strict=True) != root or root.is_relative_to(workspace)
            or workspace.is_relative_to(root)):
        raise ValueError("请核对独立头壳工作区和共享角色库原目录")
    return root


def release_root(home, identity, workspace=None):
    """A frozen M0 publication belongs to the project that owns its archive."""
    if head_workspace(workspace):
        if home.parent != character_root(workspace) or not re.fullmatch("[a-f0-9]{32}", identity):
            raise ValueError("头壳发布与共享角色库不匹配")
        return safe(workspace, ".koiforge", "head-releases", identity)
    return safe(home, "materials", "releases")


def registered_project(workspace, project):
    if project != safe(workspace, "projects", project.name):
        raise ValueError("M0 项目不在所选工作区")
    marker = read(safe(workspace, ".koiforge", "workspace.json"))
    registry = read(safe(workspace, ".koiforge", "projects.json"))
    key = read(safe(project, ".koiforge-project.json")).get("id")
    if (marker.get("version") != 2 or not re.fullmatch("[0-9a-f]{32}", key or "")
            or Path(registry.get(key, "")) != project):
        raise ValueError("请先核对第二版工作区及 M0 项目登记")
    return key


def character(home):
    if home.resolve() != home:
        raise ValueError("请使用角色原目录")
    data = read(safe(home, "character.json"))
    if (data.get("name") != home.name or not re.fullmatch("[0-9a-f]{32}", data.get("id", ""))
            or data.get("pilot", {}).get("schema") != PILOT):
        raise ValueError("试点角色身份或目录不符")
    return data


def pilot_home(project, role):
    project = Path(project).absolute()
    if project.parent.name != "projects":
        return None
    workspace = project.parent.parent
    home = safe(character_root(workspace), role)
    marker = safe(home, "character.json")
    if not marker.is_file() or "pilot" not in read(marker):
        return None
    if character(home)["pilot"].get("project_id") != registered_project(workspace, project):
        raise ValueError("试点角色与 M0 项目登记不一致")
    return home


def version_root(home, part):
    if part not in PARTS:
        raise ValueError("无效的角色模块")
    return safe(home, "materials", "modules", part, "默认")


def owner(key):
    if key in ("face", "body") or key.startswith("ref."):
        return "原图"
    if key in ("bald", "mask", "baldBase", "maskBase", "baldV2", "comboSettings"):
        return "光头分区"
    if key.startswith(("bodyQuad", "marks", "garment.", "templateCard")):
        return "身体"
    if key.startswith("hair"):
        return "头发"
    if key.startswith("top"):
        return "上装"
    if key.startswith(("bottom", "skirtBlend")):
        return "下装"
    if key.startswith(("shoe", "sock", "footwear.")):
        return "鞋袜"
    return "五官"


def original_key(role, files, *, portrait=False):
    if "face" not in files or ("body" in files) == portrait:
        raise ValueError("角色原图槽位与版本不匹配")
    face = files["face"]["sha256"]
    if portrait:
        return fingerprint([role, face])
    body = files["body"]["sha256"]
    if face == body:
        raise ValueError("角色头像与全身图重复")
    return fingerprint([role, face, body])


def verify_files(files, role, pair, *, portrait=False):
    for key, item in files.items():
        if (not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", key)
                or not re.fullmatch("[0-9a-f]{64}", item["sha256"])
                or any(files.get(k, {}).get("sha256") != v for k, v in item["parents"].items())):
            raise ValueError("模块素材或上游指纹不符 " + key)
    if original_key(role, files, portrait=portrait) != pair:
        raise ValueError("角色原图不匹配")


def _protect(home, key, item, *, portrait=False):
    """Keep one independent protected copy per SHA, including migrated hardlinks."""
    digest = item["sha256"]
    src = Path(item["source"])
    if not src.is_file() or src.resolve() != src or not re.fullmatch(r"\.[a-z0-9]{1,8}", src.suffix.lower()):
        raise ValueError("无效的素材文件 " + key)
    originals = safe(home, "originals", "imports", digest)
    derived = safe(home, "materials", "files", digest[:2])
    candidates = [p for p in originals.glob("*")] + list(derived.glob(digest + ".*"))
    if candidates:
        dest = safe(candidates[0].parent, candidates[0].name)
        if len(candidates) != 1 or not dest.is_file() or sha(dest) != digest:
            raise ValueError("角色库文件重复或指纹不符 " + key)
    else:
        method = item["method"]
        original = (owner(key) == "原图" or item.get("recipe_ids")
                    or any(word in method for word in ("上传", "导入", "付费", "方舟缓存")))
        name = "face" + src.suffix.lower() if portrait and key == "face" else src.name
        dest = safe(originals, name) if original else derived / (digest + src.suffix.lower())
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as temp:
            copy = Path(temp) / "asset"
            shutil.copyfile(src, copy)
            if sha(copy) != digest:
                raise ValueError("复制期间文件已变化 " + key)
            copy.rename(dest)
    return dict(source=dest.relative_to(home).as_posix(), filename=item.get("filename", src.name),
                sha256=digest, size=dest.stat().st_size, method=item["method"], parents=item["parents"],
                recipe_ids=item.get("recipe_ids", []),
                media_type=mimetypes.guess_type(dest.name)[0] or "application/octet-stream",
                protection="original" if dest.parent == originals else "protected")


def _links(home, part, files, refs, pair):
    parents = {name: load(home, name, version) for name, version in refs.items()}
    if any(parent["pair"] != pair for parent in parents.values()):
        raise ValueError("模块上游版本的角色原图不一致")
    inputs, outputs = [], {}
    for key, item in files.items():
        name = owner(key)
        digest = item["sha256"]
        if name == part:
            outputs[key] = dict(file_id=digest, sha256=digest, method=item["method"])
        else:
            parent = parents.get(name, {})
            if parent and parent["files"].get(key, {}).get("sha256") != digest:
                raise ValueError("上游版本与素材不匹配 " + key)
            inputs.append(dict(part=name, slot=key, sha256=digest, version=parent.get("version"),
                               version_id=parent.get("version_id")))
    return inputs, outputs


def store_version(home, info, version, refs, legacy=None):
    """Internal writer. Caller owns the role write lock or a private import stage."""
    part = info["part"]
    root = version_root(home, part)
    if (info["role"] != home.name or not HEAD_VERSION.fullmatch(version)
            or (version.startswith("h") and part not in PARTS[:3])):
        raise ValueError("无效的角色或模块版本")
    meta = character(home)
    dest = safe(root, version)
    if dest.exists():
        raise FileExistsError(dest)
    verify_files(info["files"], home.name, info["pair"], portrait=version.startswith("h"))
    inputs, outputs = _links(home, part, info["files"], refs, info["pair"])
    files = {key: _protect(home, key, item, portrait=version.startswith("h"))
             for key, item in info["files"].items()}
    data = dict(schema=SCHEMA, character_id=meta["id"], role=home.name, part=part,
                style_id="默认", version=version, version_id=uuid4().hex,
                created=datetime.now(timezone.utc).isoformat(), pair=info["pair"], files=files,
                inputs=inputs, outputs=outputs, module_refs=refs, tasks=info["tasks"], notes=info["notes"])
    if legacy:
        data["legacy"] = legacy
    data["digest"] = fingerprint(data)
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir()
        write(stage / "manifest.json", data)
        stage.rename(dest)
    return dest


def receipts(workspace, project, pairs, hashes):
    """Only retain checked receipt references. Do not copy credentials or payloads."""
    root = safe(project, "output", "character-materials")
    for batch in safe(root, "_requests").glob("*"):
        if not re.fullmatch("[0-9a-f]{64}", batch.name):
            continue
        budget = safe(root, "_requests", batch.name, "budget.json")
        if not budget.is_file() or read(budget).get("pair") not in pairs:
            continue
        for path in batch.glob("*.json"):
            if not re.fullmatch("[0-9a-f]{64}", path.stem):
                continue
            result = read(safe(batch, path.name))
            code = result["sha256"]
            if code not in hashes:
                continue
            if (fingerprint(result["recipe"]) != path.stem
                    or sha(safe(root, "_objects", code + ".png")) != code):
                raise ValueError("生成回执与原件不符")
            yield dict(sha256=code, receipt=path.relative_to(workspace).as_posix(),
                       recipe_id=path.stem, slot=result["recipe"]["slot"])


def _register_first_portrait(home, snapshot):
    """Let Studio complete a previously empty character with its first Head portrait."""
    meta = character(home)
    if meta.get("materials") or meta["pilot"].get("initial_slot") or any(snapshot.parent.glob("v*")):
        return
    item = load(home, "原图", snapshot.name)["files"]["face"]
    source = Path(item["source"])
    if source.stem != "face":
        return
    first = dict(path=source.relative_to(home.parents[1]).as_posix(), size=item["size"], sha256=item["sha256"])
    updated = dict(meta, materials=[first], pilot=dict(meta["pilot"], initial_slot="face"))
    with TemporaryDirectory(dir=home) as temp:
        staged = Path(temp) / "character.json"
        write(staged, updated)
        if character(home) != meta:
            raise ValueError("角色登记已变化，请刷新后核对头像")
        staged.replace(safe(home, "character.json"))


def save(home, packet, part):
    packet.verify()
    character(home)
    root = version_root(home, part)
    lock = safe(home, ".m0-write")
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError("角色正在保存，请稍后重试") from None
    try:
        portrait = ("body" not in packet.assets and part in PARTS[:3] and getattr(packet, "root", None)
                    and head_workspace(packet.root.parents[3]))
        prefix = "h" if portrait else "v"
        numbers = (int(p.name[1:]) for p in root.glob(prefix + "*") if HEAD_VERSION.fullmatch(p.name))
        version = f"{prefix}{max(numbers, default=0) + 1:03d}"
        files = {k: v.copy() for k, v in packet.assets.items()}
        if getattr(packet, "root", None):
            project = packet.root.parents[1]
            hashes = {f["sha256"] for f in files.values()}
            paid = list(receipts(project.parents[1], project, {packet.pair}, hashes))
            for item in files.values():
                ids = [receipt["recipe_id"] for receipt in paid if receipt["sha256"] == item["sha256"]]
                if ids:
                    item["recipe_ids"] = sorted(set(ids))
        data = dict(role=packet.name, part=part, pair=packet.pair, files=files,
                    tasks=packet.pending, notes=packet.notes)
        snapshot = store_version(home, data, version, getattr(packet, "module_refs", {}))
        if part == "原图" and version == "h001":
            _register_first_portrait(home, snapshot)
        return snapshot
    finally:
        lock.rmdir()


def load(home, part, version):
    if not HEAD_VERSION.fullmatch(version) or (version.startswith("h") and part not in PARTS[:3]):
        raise ValueError("请指定固定模块版本")
    meta = character(home)
    data = read(safe(version_root(home, part), version, "manifest.json"))
    digest = data.pop("digest", None)
    if (fingerprint(data) != digest or data.get("schema") != SCHEMA or data["character_id"] != meta["id"]
            or (data["role"], data["part"], data["version"]) != (home.name, part, version)):
        raise ValueError("模块清单已变化或角色不符 " + part + " " + version)
    data["digest"] = digest
    verify_files(data["files"], home.name, data["pair"], portrait=version.startswith("h"))
    for key, item in data["files"].items():
        source = item["source"]
        code = item["sha256"]
        path = safe(home, *source.split("/"))
        if (not source.startswith((f"originals/imports/{code}/", f"materials/files/{code[:2]}/{code}."))
                or not path.is_file() or sha(path) != code):
            raise ValueError("模块素材缺失或指纹不符 " + key)
        item["source"] = str(path)
    return data
