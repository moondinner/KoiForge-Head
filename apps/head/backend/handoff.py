"""Publish just the selected result as a normal, immutable character part."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException

from apps.launcher.backend import character_pilot as pilot, head_source, head_studio
from tools import character_assets as assets

store = pilot.store


def publish(lib, record, chosen):
    root = lib.home.parents[1]
    label = lib.look["name"] + ("·完整头部" if record["mode"] == "full" else "·头壳灰模")
    folder = store.safe(lib.home, "head", assets.name(label))
    refs = []
    for part, item in chosen.items():
        src = store.safe(store.version_root(lib.home, part), item["version"], "manifest.json")
        refs.append(assets.material_reference(root, src.relative_to(root).as_posix()))
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.glob("v*/asset.json"):
        if not assets.VERSION.fullmatch(path.parent.name):
            continue
        doc = store.read(store.safe(folder, path.parent.name, "asset.json"))
        if doc.get("head_run") == record["run"] and doc["references"] == refs:
            spec = path.parent.relative_to(lib.home).as_posix()
            assets.asset(root, store.character(lib.home), spec)
            with pilot._edit_look(lib):
                return spec

    # Use the normal character asset format. No reference to the live application's
    # project directories is needed to assemble the saved version.
    version = assets.next_version(root, folder.relative_to(root))
    dest = store.safe(folder, version)
    with TemporaryDirectory(dir=folder, prefix=".pending-") as tmp:
        stage = Path(tmp) / "part"
        stage.mkdir()
        files = []
        for i, key in enumerate(("model", "parameters", "manifest"), 1):
            source = Path(record[key])
            if source.resolve(strict=True) != source or source.stat().st_nlink != 1:
                raise ValueError("请核对原始头壳文件")
            sub = stage / f"{i:02d}"
            sub.mkdir()
            copy = sub / source.name
            with copy.open("xb") as stream:
                fingerprint = assets.fingerprint(source, stream)
            if key == "model" and fingerprint["sha256"] != record["sha256"]:
                raise ValueError("头壳模型已变化，请刷新")
            files.append(dict(path=copy.relative_to(stage).as_posix(),
                              source=f"head/{record['run']}/{source.name}", **fingerprint))
        store.write(stage / "asset.json", dict(
            id=uuid4().hex, created=datetime.now(timezone.utc).isoformat(), character=lib.role,
            character_id=lib.identity, part="head", version=version, name=label,
            head_run=record["run"], mode=record["mode"], look=lib.look["name"],
            references=refs, files=files))
        with pilot._edit_look(lib):
            if dest.exists():
                raise ValueError("版本已更新，请刷新后再交接")
            if any(assets.material_reference(root, ref["path"]) != ref for ref in refs):
                raise ValueError("头壳素材已变化，请重新核对")
            stage.rename(dest)
    return dest.relative_to(lib.home).as_posix()


def install(lab):
    @lab.app.post(head_studio.BASE + "/handoff")
    def handoff(req: head_studio.OpenResult):
        with lab.lock:
            lib = pilot.Library(lab.home, req.look, req.id, req.revision)
            chosen = head_source.selected(lib)
            release = head_source.find_release(lib, chosen)
            if not release:
                raise HTTPException(409, "请先完成当前造型的头壳制作")
            _, project = head_source.head_project(lib)
            record = head_studio._load_receipt(lib, release, project, req.run)
            spec = publish(lib, record, chosen)
            return dict(saved=spec, message=f"已交接 {spec}，可在总工作台的角色组装中选择。")
