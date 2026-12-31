"""Explicitly publish, assemble and export items in a KoiForge v2 workspace."""

import argparse
import hashlib
import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import uuid4

PARTS = ("head", "body", "hair", "clothes", "footwear", "accessories")
VERSION = re.compile(r"v[0-9]{3,}")


def name(value):
    if (not isinstance(value, str) or not value or value.endswith((" ", "."))
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
            or PureWindowsPath(value).is_reserved()):
        raise ValueError(f"非法文件名 {value!r}")
    return value


def relative(value):
    return Path(*(name(part) for part in value.replace("\\", "/").split("/")))


def safe(root, path):
    """Never follow symlinks or Windows reparse points, even on the last component."""
    current = root
    for part in path.parts:
        current /= name(part)
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError(f"不支持链接 {current}")
    return current


def read(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"清单格式错误 {path}")
    return data


def fingerprint(source, dest=None):
    """Hash the bytes read. Copy only the file explicitly requested by the caller."""
    before = source.stat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"请选择普通文件 {source}")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            if dest is not None:
                dest.write(chunk)
    after = source.stat()
    if not os.path.samestat(before, after) or (before.st_size, before.st_mtime_ns) != (
        after.st_size, after.st_mtime_ns
    ):
        raise ValueError(f"文件仍在写入 {source}")
    return {"size": before.st_size, "sha256": digest.hexdigest()}


def save(root, folder, filename, data, files=(), *, directories=()):
    """Only expose a finished version. Never append files to an existing version."""
    target = safe(root, folder)
    if target.exists():
        raise FileExistsError(f"目标已存在 {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".pending-") as temporary:
        stage = Path(temporary) / "package"
        stage.mkdir()
        for sub in directories:
            (stage / sub).mkdir()
        entries = []
        for item in files:
            output, _, source = item.partition("=")
            dest, src = relative(output), relative(source)
            if src.parts[0] not in ("characters", "experiments", "projects", "temp"):
                raise ValueError(f"请选择工作区中的素材或产物 {source}")
            file = stage / dest
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("xb") as writer:
                info = fingerprint(safe(root, src), writer)
            entries.append(dict(path=dest.as_posix(), source=src.as_posix(), **info))
        if entries:
            data["files"] = entries
        data.update(id=uuid4().hex, created=datetime.now(timezone.utc).isoformat())
        with (stage / filename).open("x", encoding="utf8") as manifest:
            json.dump(data, manifest, ensure_ascii=False, indent=2)
            manifest.write("\n")
        stage.rename(target)
    return target / filename


def next_version(root, folder):
    base = safe(root, folder)
    versions = (int(p.name[1:]) for p in base.glob("v*") if VERSION.fullmatch(p.name))
    return f"v{max(versions, default=0) + 1:03d}"


def material_reference(root, raw):
    path = relative(raw)
    if (len(path.parts) < 4 or path.parts[0] != "characters"
            or path.parts[2] not in ("originals", "materials")):
        raise ValueError("共享素材必须来自角色库 originals 或 materials")
    return dict(path=path.as_posix(), **fingerprint(safe(root, path)))


def asset(root, info, spec):
    parts = relative(spec).parts
    if len(parts) != 3 or parts[0] not in PARTS or not VERSION.fullmatch(parts[2]):
        raise ValueError("部件引用需写明 部件/款式/v001")
    part, style, version = parts
    path = Path("characters", info["name"], *parts, "asset.json")
    manifest = safe(root, path)
    data = read(manifest)
    if (data["character_id"], data["part"], data["name"], data["version"]) != (
        info["id"], part, style, version
    ):
        raise ValueError(f"部件身份不匹配 {spec}")
    for item in data["files"]:
        file = safe(manifest.parent, relative(item["path"]))
        if fingerprint(file)["sha256"] != item["sha256"]:
            raise ValueError(f"已发布的文件发生变化 {file}")
    for ref in data["references"]:
        if material_reference(root, ref["path"]) != ref:
            raise ValueError(f"共享素材发生变化 {ref['path']}")
    return dict(asset="/".join(parts), id=data["id"], path=path.as_posix(), **fingerprint(manifest))


def run(args):
    supplied = Path(args.workspace).absolute()
    if supplied.is_symlink() or supplied.is_junction():
        raise ValueError("请直接选择工作区原目录")
    root = supplied.resolve(strict=True)
    marker = safe(root, Path(".koiforge/workspace.json"))
    if read(marker).get("version") != 2:
        raise ValueError("请选择 KoiForge 第二版工作区")
    character = name(args.character)
    home = Path("characters", character)
    if args.action == "init":
        return save(root, home, "character.json", dict(name=character, materials=[]),
                    directories=("originals", "materials", "assemblies", *PARTS))
    info = read(safe(root, home / "character.json"))
    if info["name"] != character or not re.fullmatch("[0-9a-fA-F]{32}", info["id"]):
        raise ValueError("角色名称或 ID 与目录不符")
    label = name(args.label)
    data = dict(name=label, character_id=info["id"], character=character)
    if args.action == "publish":
        folder = home / args.part / label
        refs = [material_reference(root, raw) for raw in args.ref]
        data.update(part=args.part, references=refs)
        filename = "asset.json"
    elif args.action == "assemble":
        slots = {}
        for item in args.parts:
            key, sep, source = item.partition("=")
            if not sep:
                source, key = item, relative(item).parts[0]
            if name(key) in slots:
                raise ValueError(f"重复槽位 {key}，请使用 槽位=部件/款式/v001")
            slots[key] = asset(root, info, source)
        data["parts"] = slots
        return save(root, home / "assemblies" / label, "assembly.json", data)
    else:
        folder = Path("exports", character, label)
        filename = "manifest.json"
        if args.asset:
            data["asset"] = asset(root, info, args.asset)
        else:
            path = home / "assemblies" / name(args.assembly) / "assembly.json"
            manifest = safe(root, path)
            assembly = read(manifest)
            if (assembly["character_id"], assembly["name"]) != (info["id"], args.assembly):
                raise ValueError("组装方案身份不匹配")
            for locked in assembly["parts"].values():
                if asset(root, info, locked["asset"]) != locked:
                    raise ValueError(f"锁定版本发生变化 {locked['asset']}")
            data["assembly"] = dict(id=assembly["id"], path=path.as_posix(),
                                    parts=assembly["parts"], **fingerprint(manifest))
    version = next_version(root, folder)
    data["version"] = version
    return save(root, folder / version, filename, data, args.file)


def main(argv=None):
    parser = argparse.ArgumentParser(description="KoiForge 角色资产管理")
    parser.add_argument("--workspace", required=True, help="工作区根目录")
    subs = parser.add_subparsers(dest="action", required=True)
    new = subs.add_parser("init", help="创建角色目录和内部 ID")
    publish = subs.add_parser("publish", help="手动保存新部件版本")
    assemble = subs.add_parser("assemble", help="建立固定版本组装方案")
    export = subs.add_parser("export", help="交付选中的成品文件")
    for command in (new, publish, assemble, export):
        command.add_argument("character", metavar="角色名")
    publish.add_argument("part", choices=PARTS)
    publish.add_argument("label", metavar="款式")
    publish.add_argument("--ref", action="append", default=[], help="共享素材的工作区相对路径，可重复")
    assemble.add_argument("label", metavar="方案名")
    assemble.add_argument("parts", nargs="+", metavar="[槽位=]部件/款式/v001")
    export.add_argument("label", metavar="交付名")
    source = export.add_mutually_exclusive_group(required=True)
    source.add_argument("--assembly", metavar="方案名")
    source.add_argument("--asset", metavar="部件/款式/v001")
    for command in (publish, export):
        command.add_argument("--file", required=True, action="append",
                             help="包内路径=工作区相对源文件路径，可重复")
    args = parser.parse_args(argv)
    try:
        print(run(args))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
