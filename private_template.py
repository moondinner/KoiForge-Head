"""Import only known data, never code, from the operator's private template."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, BadZipFile

def digest(data):
    return hashlib.sha256(data).hexdigest()

def ensure(root, select=None, *, source=None):
    core = root / "runtime/custom_nodes/koiforge_kkm"
    engine = core / "engine"
    origin = json.loads((core/"origin.json").read_bytes())
    workers = origin["workers"]
    pins = {k:v for k,v in workers.items() if k.startswith(("cache/","resources/"))}
    marker=core/'generated-data.json'
    if marker.exists():
        local=json.loads(marker.read_bytes())
        mouth = 'resources/KK_mouth_mapping_v46/mouth_catalog.json'
        if origin.get('native_mouth_sha256') and local.get(mouth)==origin['native_mouth_sha256']:
            pins[mouth]=local[mouth]
        if set(local)!=set(pins) or any(local[k]!=pins[k] for k in pins if k.endswith(('weights.json','mouth_catalog.json'))):
            raise ValueError('本机模板清单与引擎不匹配')
        pins=local
    if len(pins)!=10:
        raise ValueError("模板登记数量异常")
    missing = []
    for k,h in pins.items():
        p = engine/k
        if p.resolve()!=p or not p.is_relative_to(engine) or p.suffix not in (".json",".npz"):
            raise ValueError("模板路径无效")
        if not p.exists():
            missing.append(k)
        elif digest(p.read_bytes())!=h:
            raise ValueError("已有模板校验失败，请使用新解压的程序目录")
    if not missing:
        return True
    source = source or os.getenv("KOI_HEAD_TEMPLATE")
    if not source and select:
        source = select()
        if not source:
            return False
    if not source:
        raise ValueError("请先启动 Head.cmd 导入匹配的私有模板")
    with ZipFile(source) as z, TemporaryDirectory(dir=engine) as temp:
        if sorted(z.namelist())!=sorted(pins):
            raise ValueError("模板文件清单不匹配")
        for k,h in pins.items():
            if z.getinfo(k).file_size>32*1024*1024:
                raise ValueError("模板文件过大")
            raw=z.read(k)
            if digest(raw)!=h:
                raise ValueError("模板版本不匹配 " + k)
            if k in missing:
                p=Path(temp)/k
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(raw)
        for k in missing:
            dest=engine/k
            dest.parent.mkdir(parents=True,exist_ok=True)
            (Path(temp)/k).rename(dest)
    return True


def needed(root):
    return not ensure(root,lambda: None)

def generate(root, paths, *, native_assets=None):
    import subprocess
    if native_assets is None and not needed(root):
        return
    with TemporaryDirectory(prefix='head-template-') as d:
        folder=Path(d)
        bundle=folder/'local.zip'
        cmd=[root/'native/python.exe','-I','-B','-X','utf8',root/'make_template.py',
             paths['KK_GAME'],folder/'stage/native' if native_assets else paths['KK_PMX_EXPORT'],
             folder/'stage',bundle]
        result=subprocess.run(cmd,cwd=root,capture_output=True,timeout=900,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            lines=result.stderr.decode('utf8','replace').strip().splitlines()
            detail=next((s for s in lines if s.startswith(('ValueError:', 'FileNotFoundError:', 'ModuleNotFoundError:'))),'请检查游戏版本、原始文件及磁盘空间。')
            raise ValueError('本机模板生成失败。'+detail[:360])
        core=root/'runtime/custom_nodes/koiforge_kkm'
        reference=json.loads((core/'origin.json').read_bytes())['workers']
        keys={k for k in reference if k.startswith(('resources/','cache/'))}
        with ZipFile(bundle) as z:
            if sorted(keys)!=sorted(z.namelist()):raise ValueError('生成文件数异常')
            pins={k:digest(z.read(k)) for k in keys}
        marker=core/'generated-data.json'
        if marker.exists() and json.loads(marker.read_bytes())!=pins:
            raise ValueError('已有本机模板与所选资源不同，请使用新的解压目录')
        if not marker.exists() and any(pins[k]!=reference[k] for k in pins):
            with marker.open('x',encoding='utf8') as stream:
                json.dump(pins,stream,sort_keys=True)
        ensure(root,source=bundle)
        if native_assets:
            import shutil
            shutil.copytree(folder/'stage/native',native_assets)
