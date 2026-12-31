"""Build a self-contained Windows Head distribution from this source tree."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4
import zipfile

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"
UI = Path("apps/head/frontend")


def literal(root, name):
    path = root / name
    if (not name or path.resolve() != path or not path.is_relative_to(root)
            or path.relative_to(root).as_posix() != name or ".." in path.parts or ":" in name):
        raise ValueError(name)
    return path


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack(file, target):
    with zipfile.ZipFile(file) as z:
        for item in z.infolist():
            if item.is_dir():
                continue
            path = literal(target, item.filename)
            path.parent.mkdir(exist_ok=True, parents=True)
            with z.open(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)


def execute(cmd, cwd):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
           ("NODE_", "KOI", "KK_", "PYTHON", "VIRTUAL_ENV", "ARK_", "BLENDER_", "TCL_", "TK_"))}
    env.update(PATH=os.pathsep.join([str(VENDOR), env["SYSTEMROOT"], str(Path(env["SYSTEMROOT"])/"System32")]),
               PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def stage_sources(dst, frontend):
    def copy(source, target):
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source, target)
    for name in (ROOT / "sources.txt").read_text("utf8").splitlines():
        src = literal(ROOT, name)
        rel = Path(name)
        if src.suffix==".py":
            compile(src.read_bytes(), name, "exec")
        if rel.is_relative_to(UI):
            copy(src, frontend / name)
            continue
        if name.startswith(("tests/", "test_")):
            continue
        copy(src, dst / name)
    def install_operation(name, file):
        copy(dst / file, dst / "runtime/custom_nodes" / name)
    install_operation("koiforge_character/library.py","apps/head/backend/portrait/library.py")
    install_operation("koiforge_character/studio_ark.py","integrations/head/studio_ark.py")

    for prefix in ["apps/head/backend/kkm","integrations/head"]:
        for p in (dst / prefix).rglob("*.py"):
            rel = p.relative_to(dst / prefix)
            if rel.parts[0].startswith("koiforge_"):
                install_operation(rel, p.relative_to(dst))
    prompts = dst / "runtime/custom_nodes/koiforge_character/prompts.json"
    data = json.loads(prompts.read_bytes())
    data["mask"] = (dst / "apps/head/backend/mask_prompt.txt").read_text("utf8").strip()
    prompts.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")

def build(dst, temp):
    print("[1/5] 检查源码和离线运行库",flush=True)
    lock=json.loads((ROOT/"dependencies.json").read_bytes())
    for name, digest in lock.items():
        src=literal(VENDOR,name)
        if not src.is_file() or sha(src)!=digest:
            raise ValueError("缺少或损坏的依赖文件 " + name)
        if name.startswith("python/"):
            target=dst/name
            target.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(src,target)
    for name in ("node.exe","native.zip","ui.zip","python/python.exe"):
        if name not in lock:
            raise ValueError(name)
    import runpy
    sys.path.insert(0,str(ROOT))
    try:
        runpy.run_path(str(ROOT/"community_export.py"))["verify"]()
    finally:
        sys.path.pop(0)
    stage_sources(dst,temp)
    if (dst/"node.exe").exists() or any(p.name != "LICENSE-OpenAGI" for p in (dst/"apps/openagi").iterdir()):
        raise ValueError("Unexpected external workflow runtime")

    print("[2/5] 编译头壳工作台前端",flush=True)
    web=temp/UI
    unpack(VENDOR/"ui.zip",web)
    for args in (["node_modules/typescript/bin/tsc","--noEmit"],["node_modules/vite/bin/vite.js","build"]):
        execute([VENDOR/"node.exe",*args],web)
    if not (web/"dist/index.html").is_file():
        raise ValueError("未生成前端入口")
    packages=json.loads((web/"dist/packages.json").read_bytes())
    if not {"react","three","lucide"}.issubset(packages):
        raise ValueError("Incomplete frontend inventory")
    notices=(dst/"notices/frontend.txt").read_text("utf8")
    for package in packages:
        folder=literal(web,"node_modules/"+package)
        version=json.loads((folder/"package.json").read_bytes())["version"]
        if f"## {package} {version} " not in notices or (folder/"LICENSE").read_text("utf8").strip() not in notices:
            raise ValueError("Missing frontend license: "+package)
    shutil.copytree(web/"dist",dst/UI/"dist")
    print("[3/5] 组装外部 Blender 适配器、原生解释器和 KKM 工具",flush=True)
    for name in ("native",):
        unpack(VENDOR/(name+".zip"),dst)
    print("[4/5] 验证便携程序和原生引擎",flush=True)
    execute([dst/"native/python.exe","-B","-I","-c","import cv2, numpy, scipy, UnityPy, PIL"],dst)
    print("本机 Blender 在首次运行时检查")
    execute([dst/"python/python.exe","-I","-B","-X","utf8","-c", """
import sys, pathlib, tempfile, os
root=pathlib.Path.cwd()
sys.path[:0]=[str(root),str(root/'runtime'),str(root/'runtime/custom_nodes'),str(root/'apps/head/tasks')]
import launch_portable, head_wizard, uvicorn, tkinter, catalog, native_media
from start_head import M0,K0
from apps.head.backend.app import Head
from integrations.head import studio_ark
from custom_nodes.koiforge_kkm_v2 import stages,show
import numpy as np
if studio_ark.TARGET!=head_wizard.TARGET:raise RuntimeError('credential target')
import hashlib,json
core=root/'runtime/custom_nodes/koiforge_kkm'
for k,h in json.loads((core/'origin.json').read_bytes())['workers'].items():
    p=core/'engine'/k
    if k.startswith(('cache/','resources/')):
        if p.exists(): raise ValueError('禁止内置私有模板')
    elif hashlib.sha256(p.read_bytes()).hexdigest()!=h: raise ValueError(k)
for p in root.rglob('*'):
    if p.name.lower()=='fmod.dll' or p.name.lower().startswith('opencv_videoio_ffmpeg'):
        raise ValueError(p.name)
os.chdir(root/'runtime')
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)
    (p/'input').mkdir()
    (p/'output').mkdir()
    catalog.configure(p)
    specs,actions,warnings=catalog.load(M0+K0,[])
    if warnings:raise RuntimeError(warnings)
    assert show(np.zeros((1,8,8,3),dtype=np.float32)).preview.shape == (1,8,8,3)
    if set(sys.modules) & {'folder_paths','nodes','comfy','comfyui','torch'}:
        raise RuntimeError('External node runtime loaded')
    if len(actions)!=48: raise ValueError('Incomplete head operations')
    print('Head verified',len(actions),'operations')
"""],dst)


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--folder-only",action="store_true")
    args=cli.parse_args()
    out=ROOT/"dist"
    out.mkdir(exist_ok=True)
    if out.resolve()!=out:raise ValueError(out)
    name="Head-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:5]
    with tempfile.TemporaryDirectory(dir=out,prefix=".build-") as d:
        base=Path(d)
        stage=base/"Head"
        build(stage,base/"src")
        print("[5/5] 输出便携版",flush=True)
        if not args.folder_only:
            import runpy
            local_names=runpy.run_path(str(ROOT/'local_runtime.py'))['RUNTIME_NAMES']
            archive=base/"portable.zip"
            with zipfile.ZipFile(archive,"x",zipfile.ZIP_DEFLATED,compresslevel=1) as z:
                for f in stage.rglob("*"):
                    if f.is_file() and f.name.lower() not in local_names:
                        z.write(f,f.relative_to(base).as_posix())
            archive.rename(out/(name+".zip"))
        stage.rename(out/name)
    print("构建完成",out/name,flush=True)


if __name__=="__main__":
    main()


