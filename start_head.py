"""Local-only development server for the exported Head source tree."""
import argparse
import json
import os
import re
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
M0 = ["koiforge_character", "koiforge_combo", "koiforge_m0_upload"]
K0 = ["koiforge_kkm" + suffix for suffix in ("", "_dual", "_earless", "_region", "_v2", "_width")]


def write(path, obj):
    with path.open("x", encoding="utf8") as stream:
        json.dump(obj, stream, ensure_ascii=False)


def initialize(base, name, project_id=None):
    base.mkdir(parents=True, exist_ok=True)
    target = base / "source-v1"
    if not target.exists():
        if any(base.iterdir()):
            raise ValueError("请选择空数据目录")
        with TemporaryDirectory(dir=base) as tmp:
            stage = Path(tmp) / "source-v1"
            home = stage / "workspace"
            for sub in ("projects", "experiments", "exports", "temp/projects", "temp/cache", ".koiforge/head-releases"):
                (home / sub).mkdir(parents=True)
            (stage / "characters").mkdir()
            index = {}
            m, k = project_id or uuid4().hex, uuid4().hex
            for key, title, nodes in ((m, name, M0), (k, "EXP-001 KK头壳", K0)):
                folder = home / "projects" / title
                for sub in ("blueprints", "input", "output", "user/default/workflows"):
                    (folder / sub).mkdir(parents=True)
                write(folder / ".koiforge-project.json", {"id": key, "experiment": "EXP-001"})
                write(folder / ".koiforge-nodes.json", nodes)
                index[key] = str(target / folder.relative_to(stage))
            write(home / ".koiforge/workspace.json", {"version": 2, "id": uuid4().hex})
            write(home / ".koiforge/projects.json", index)
            write(home / ".koiforge/m0-projects.json", {k: m})
            stage.rename(target)
    for folder in (target / "characters", target / "workspace", target / "workspace/.koiforge"):
        if folder.resolve(strict=True) != folder:
            raise ValueError("数据目录不支持链接")
    return target


def create(base, url, portable=False, shared=None):
    from apps.head.backend.app import Head, pilot
    project_id = None
    if shared:
        shared = shared.resolve(strict=True)
        if shared.name != "characters" or not shared.is_dir():
            raise ValueError("请选择角色库的 characters 目录")
        for folder in shared.iterdir():
            marker = pilot.store.safe(shared, folder.name, "character.json")
            if marker.is_file():
                meta = pilot.store.read(marker)
                if "pilot" in meta:
                    key = meta["pilot"]["project_id"]
                    if not re.fullmatch("[0-9a-f]{32}", key) or project_id not in (None, key):
                        raise ValueError("共享角色库的项目标识不一致")
                    project_id = key
    target = initialize(base.resolve(), pilot.PROJECT, project_id)
    home = target / "workspace"
    roles = target / "characters"
    if shared:
        roles = shared.resolve(strict=True)
        if not roles.is_dir() or roles.is_relative_to(home) or home.is_relative_to(roles):
            raise ValueError("请指定独立的共享角色目录")
    os.environ.update(KOI_HOME=str(home), KOI_FORGE_ROOT=str(ROOT), KOIFORGE_HEAD_HOME=str(home),
                      KOIFORGE_HEAD_CHARACTERS=str(roles))
    projects = json.loads((home / ".koiforge/projects.json").read_bytes())
    if project_id and projects.get(project_id) != str(home / "projects" / pilot.PROJECT):
        raise ValueError("共享库与当前项目不匹配，请用 --data 指定新的空工作区")
    config = dict(workspace=str(home), characters=str(roles), projects=projects, nodes=M0+K0,
                  python="", runtime=str(ROOT / "unconfigured"), configured=False)
    head = Head(ROOT, config, url)
    if portable:
        from portable_engine import prepare
        config.update(prepare(ROOT, projects))
        head.app.state.head = head
    head.mount()
    return head.app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path(os.getenv("LOCALAPPDATA", Path.home())) / "KoiForgeHeadSource")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--characters", type=Path)
    args = parser.parse_args()
    if not (ROOT / "apps/head/frontend/dist/index.html").is_file():
        parser.error("请先执行 Build.cmd")
    if args.portable:
        if args.data == Path(os.getenv("LOCALAPPDATA", Path.home())) / "KoiForgeHeadSource":
            args.data = args.data.with_name("KoiForgeHeadPortable")
    import uvicorn
    url = f"http://127.0.0.1:{args.port}"
    app = create(args.data, url, args.portable, args.characters)
    print("独立制作模式" if args.portable else "本地素材库模式", url, args.data, flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)
