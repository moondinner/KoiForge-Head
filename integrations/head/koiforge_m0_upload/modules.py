"""Versioned module hand-offs. Only the final workflow publishes to the K0 library."""
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from . import Detail, asset_store, core, pilot

PARTS = ("原图", "光头分区", "五官", "身体", "头发", "上装", "下装", "鞋袜")
LATEST = "最新"
SKIP = "跳过"
VERSION = re.compile(r"v[0-9]{3,}")


def folder(role, part):
    if part not in PARTS or Path(role).is_reserved():
        raise ValueError("无效的角色或模块")
    home = pilot_home(role)
    if home:
        return asset_store.version_root(home, part)
    base = core.paths()[1].parent
    path = base / "m0-modules" / core.name_check(role) / part
    if path.resolve() != path:
        raise ValueError("模块目录不支持链接")
    return path


def pilot_home(role):
    return asset_store.pilot_home(core.paths()[1].parents[1], core.name_check(role))


def versions(path):
    return sorted((p for p in path.glob("v*") if VERSION.fullmatch(p.name) and p.is_dir()),
                  key=lambda p: int(p.name[1:]))


def store(packet, part):
    packet.verify()
    home = pilot_home(packet.name)
    if home:
        return asset_store.save(home, packet, part)
    base = folder(packet.name, part)
    base.mkdir(parents=True, exist_ok=True)
    previous = versions(base)
    number = int(previous[-1].name[1:]) + 1 if previous else 1
    dest = base / f"v{number:03d}"
    with TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir()
        files = {}
        for key, record in packet.assets.items():
            src = packet.path(key)
            path = stage / (key + src.suffix.lower())
            shutil.copyfile(src, path)
            if core.sha(path) != record["sha256"]:
                raise ValueError("复制过程中素材发生变化 " + key)
            files[key] = {**record, "source": path.name}
        info = dict(role=packet.name, part=part, pair=packet.pair, version=dest.name,
                    files=files, tasks=packet.pending, notes=packet.notes)
        info["digest"] = core.fingerprint(info)
        core.write(stage / "manifest.json", info)
        stage.rename(dest)
    return dest


def read(role, part, version, base=None):
    root = folder(role, part)
    if version == LATEST:
        choices = versions(root)
        if not choices:
            return None
        path = choices[-1]
    elif (VERSION.fullmatch(version) or (asset_store.HEAD_VERSION.fullmatch(version)
            and asset_store.head_workspace(core.paths()[1].parents[3]) and pilot_home(role))):
        path = root / version
    else:
        raise ValueError(part + " 版本请填 最新 或 v001 等版本号")
    manifest = path / "manifest.json"
    if not manifest.is_file() or manifest.resolve() != manifest:
        raise ValueError(f"没有可用的 {role} {part} {path.name}")
    home = pilot_home(role)
    if home:
        info = asset_store.load(home, part, path.name)
        files = info["files"]
    else:
        info = core.read(manifest)
        digest = info.pop("digest")
        if (digest != core.fingerprint(info) or info["role"] != role or info["part"] != part
                or info["version"] != path.name):
            raise ValueError("模块清单已改变或角色不符 " + str(path))
        files = {}
        for key, item in info["files"].items():
            src = path / item["source"]
            if (not re.fullmatch(r"[A-Za-z0-9_.-]+", key)
                    or src.parent != path or src.stem != key or src.resolve() != src
                    or core.sha(src) != item["sha256"]):
                raise ValueError("模块素材校验失败 " + key)
            files[key] = {**item, "source": str(src)}
    portrait = path.name.startswith("h")
    pair = asset_store.original_key(role, files, portrait=portrait)
    if pair != info["pair"] or (base and base.pair != pair):
        raise ValueError(f"{part} {path.name} 的角色原图不一致，请指定匹配版本或跳过该模块")
    if base is None:
        slots = ("face",) if portrait else ("face", "body")
        images = tuple(core.rgb(Path(files[k]["source"])) for k in slots)
        result = core.Packet(role, images=images)
    else:
        result = base.branch()
    result.pair, result.assets = pair, files
    result.module_refs = {**info.get("module_refs", {}), part: path.name}
    result.notes, result.pending = info["notes"], info["tasks"]
    result.notes.append(f"{part} {path.name}")
    result.verify()
    return result


def source(role, version):
    role = core.name_check(role)
    saved = None if version == "角色库" else read(role, "原图", version)
    if saved is not None and pilot_home(role):
        return saved
    local = None
    if (core.source_dir() / role).is_dir():
        local = core.Packet(role, core.role_path(role))
    if saved is None:
        if local is None:
            raise ValueError("请先运行 00 角色原图，或检查角色名")
        return local
    if local and local.pair == saved.pair and not pilot_home(role):
        saved.inbox, saved.baseline = local.inbox, local.baseline
    return saved


def missing_head(p):
    if p.hash("bald") and p.hash("mask"):
        return []
    if p.hash("bald") or p.hash("mask"):
        return ["五官分区" if p.hash("bald") else "成品光头"]
    return [label for key, label in (("baldBase", "基础光头"), ("maskBase", "基础分区"),
                                     ("baldV2", "V2 参考图")) if not p.hash(key)]


def resume_head(p, version, files):
    auto = version == "最新未完成"
    home = pilot_home(p.name)
    if auto and home:
        for path in reversed(versions(folder(p.name, "光头分区"))):
            item = asset_store.load(home, "光头分区", path.name)
            if item["pair"] == p.pair:
                version = path.name
                break
        else:
            return False
    old = read(p.name, "光头分区", LATEST if version == "最新未完成" else version, p)
    if old is None or not missing_head(old):
        if not auto:
            raise ValueError("所选头部版本已经完成，可直接运行 02 五官")
        return False
    # Restore actual inputs, never the previous budget, pending tasks or notes.
    direct = bool(old.hash("bald") or old.hash("mask"))
    if home and not direct and "mask" in files and "bald" not in files and old.hash("baldBase"):
        raise ValueError("基础光头只能用于融合。请一并上传配套的成品光头，或移除单独上传的分区图后续作。")
    reused = []
    for key, src in (("bald", "bald" if direct else "baldBase"),
                     ("mask", "mask" if direct else "maskBase"), ("baldV2", "baldV2")):
        if key in files or not old.hash(src):
            continue
        if key == "mask" and "bald" in files:
            continue
        if key == "baldV2" and (files or direct):
            continue
        deps = ["bald"] if key == "mask" and p.hash("bald") else ["face"]
        p.put(key, old.path(src), deps, "续作复用 " + old.notes[-1])
        reused.append(src)
    if reused:
        p.notes.append(old.notes[-1] + " 续作复用 " + "、".join(reused))
    return direct


def head_status(p):
    missing = missing_head(p)
    if not missing:
        return "光头与分区已齐，可运行 02 五官"
    reason = "批次额度已用完。" if any("批次上限" in s for s in p.notes) else ""
    return (reason + "缺少 " + "、".join(missing) +
            "。请回到 01 光头分区，上传成品或用新批次续作，完成后再运行 02 五官。")


class Source:
    def run(self, 角色, 原图版本, mode, max_requests, batch, model):
        online = mode == "付费补齐缺图"
        if online and (not batch.strip() or not 1 <= max_requests <= 24):
            raise ValueError("请设置批次名和请求上限")
        p = source(角色, 原图版本)
        p.module_source = True
        p.settings = dict(generate=online, model=model, cap=max_requests, batch=batch.strip())
        return (p,)


class Upstream:
    def run(self, 原图, 模块, 版本):
        p = None if 模块 == "身体" and 版本 == "本地标点" else read(原图.name, 模块, 版本, 原图)
        if p is None:
            if 模块 == "光头分区":
                raise ValueError("请先运行 01 光头分区并保存该角色的头部素材")
            # A clothing-only run needs body landmarks, never an online body request.
            p = 原图.branch()
            core.prepare.proportions(p, core.rgb(p.path("body")), "")
            p.notes.append("未保存身体模块，仅使用本地标点")
        if 模块 == "光头分区" and not (p.hash("bald") and p.hash("mask")):
            raise ValueError(p.name + " " + p.notes[-1] + " · " + head_status(p))
        return (p,)


class Save:
    def run(self, 素材, 模块):
        path = store(素材, 模块)
        if 模块 == "光头分区":
            return (f"{path}\n{head_status(素材)}",)
        pending = "、".join(素材.pending) or "无"
        return (f"{path}\n待补或复核  {pending}",)


def freeze(home, look, selected, dest, info):
    meta = asset_store.character(home)
    record = dict(schema="m0-release/1", character_id=meta["id"], project_id=meta["pilot"]["project_id"],
                  look=look, parts={k: v["version"] for k, v in selected.items()},
                  versions={k: dict(id=v["version_id"], digest=v["digest"]) for k, v in selected.items()},
                  compatibility=dict(folder=dest.name, version=info["version"], head=info["head_folder"],
                                     complete=info["head_complete"]),
                  files={k: v["sha256"] for k, v in info["files"].items()})
    key = asset_store.fingerprint(record)
    workspace = core.paths()[1].parents[3]
    target = asset_store.safe(asset_store.release_root(home, meta["id"], workspace), key[:16])
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp) / "release"
            stage.mkdir()
            asset_store.write(stage / "release.json", dict(record, id=target.name, digest=key,
                                                          created=datetime.now(timezone.utc).isoformat()))
            stage.rename(target)
    saved = asset_store.read(asset_store.safe(target, "release.json"))
    if saved.get("digest") != key or any(saved.get(k) != v for k, v in record.items()):
        raise ValueError("已发布的同名记录不一致，保留原文件")


class Merge:
    def run(self, 角色, 原图版本, 造型="", **versions_by_part):
        home = pilot_home(角色)
        if home:
            pins = {"原图": 原图版本, **{k: v.strip() for k, v in versions_by_part.items() if v.strip() != SKIP}}
            pattern = (asset_store.HEAD_VERSION if asset_store.head_workspace(core.paths()[1].parents[3])
                       else VERSION)
            if not all(pattern.fullmatch(v) for v in pins.values()):
                raise ValueError("试点角色发布需指定固定版本或跳过，请从角色资产页打开 09")
            selected = {k: asset_store.load(home, k, v) for k, v in pins.items()}
            pilot.check(selected)
        p = source(角色, 原图版本)
        chosen = []
        for part in PARTS[1:]:
            version = versions_by_part[part].strip()
            if version == SKIP:
                continue
            saved = read(p.name, part, version, p)
            if saved is not None:
                # A head snapshot may carry matching historical features for the
                # detail workflow. They must not override its explicit uploads.
                if part == "光头分区":
                    for key in Detail.slots.values():
                        saved.assets.pop(key, None)
                try:
                    p.combine(saved)
                except ValueError as error:
                    raise ValueError(f"{part} 与所选上游不匹配，请指定一致版本或重新准备该模块。{error}") from error
                chosen.append(saved.notes[-1])
        if not chosen:
            raise ValueError("尚未选择任何已保存模块")
        p.pending = {k: v for k, v in p.pending.items() if k not in p.assets}
        dest, info = p.publish()
        if home:
            freeze(home, 造型, selected, dest, info)
        summary = "、".join(chosen) + "\n待补或复核  " + ("、".join(info["tasks"]) or "无")
        return str(dest / "manifest.json"), summary
