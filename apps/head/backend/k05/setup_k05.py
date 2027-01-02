"""Configure only user-owned resources, never ship game files with source."""
import argparse, json, os, shutil, subprocess, sys, tempfile, venv
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--home',type=Path,required=True)
    p.add_argument('--game',type=Path)
    p.add_argument('--blender',type=Path)
    p.add_argument('--shaders',type=Path)
    p.add_argument('--offline',action='store_true')
    a=p.parse_args()
    if sys.version_info[:2] != (3,14):p.error('请选择 Python 3.14 x64')
    if not (a.game and a.blender and a.shaders):
        import tkinter as tk
        from tkinter import filedialog
        tk.Tk().withdraw()
        def pick(label,filename):
            result=filedialog.askopenfilename(title=label,filetypes=[(label,filename)])
            if not result:raise SystemExit(1)
            return Path(result)
        a.game=a.game or pick('选择 KK 主程序','Koikatu.exe').parent
        a.blender=a.blender or pick('选择 Blender','blender.exe')
        a.shaders=a.shaders or pick('选择本机生成的 Shader','opaque_shader.bundle').parent
    a.home=a.home.resolve()
    game=a.game.resolve()
    blender=a.blender.resolve()
    names=('fixed_iris_gaze.bundle','opaque_shader.bundle')
    for path in (blender,game/'Koikatu.exe',game/'BepInEx/plugins/KKAPI.dll',game/'abdata/list/characustom/00.unity3d',*(a.shaders/n for n in names)):
        if not path.is_file():raise FileNotFoundError(path)
    dest=a.home/'k05-python'
    exe=dest/'Scripts/python.exe'
    if not exe.exists():venv.create(dest,with_pip=True)
    lock=Path(__file__).with_name('requirements.txt')
    if not a.offline:
        subprocess.run([exe,'-I','-m','pip','install','--only-binary=:all:','--no-binary=tpk-ar','--retries=8','--timeout=45','--index-url','https://pypi.org/simple','-r',lock],check=True)
    subprocess.run([exe,'-I','-c',"""import importlib.metadata as m,sys,UnityPy,msgpack,numpy,PIL
for line in open(sys.argv[1]):
 name,version=line.strip().split('==')
 if m.version(name)!=version:raise RuntimeError(name)
for path,shader in zip(sys.argv[2:],['STB/FixedIrisGaze','Unlit/Texture']):
 objects=list(UnityPy.load(path).objects)
 if sum(o.type.name=='Material' for o in objects)!=1 or [o.read_typetree()['m_ParsedForm']['m_Name'] for o in objects if o.type.name=='Shader']!=[shader]:raise ValueError(path)
""",lock,*(a.shaders/n for n in names)],check=True)
    target=a.home/'resources/k05'
    target.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.home) as tmp:
        for name in names:
            shutil.copyfile(a.shaders/name,Path(tmp)/name)
            os.replace(Path(tmp)/name,target/name)
        cfg=Path(tmp)/'settings.json'
        cfg.write_text(json.dumps(dict(game=str(game),blender=str(blender)),indent=2),'utf8')
        os.replace(cfg,a.home/'k05-local.json')
    print('K0.5 环境检查完成',a.home)
if __name__=='__main__':main()
