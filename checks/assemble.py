"""Copy only reviewed source files to a new directory; never merge into an existing build."""
import hashlib, json, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from source_check import ROOT,check

def assemble(adapter,dest):
    check()
    if dest.exists() or dest.is_relative_to(ROOT) or dest.is_relative_to(adapter):
        raise ValueError('Choose a new output directory outside both repositories')
    files=json.loads((ROOT/'checks/rc1-files.json').read_bytes())
    scripts=set((ROOT/'blender-workers.txt').read_text('utf8').splitlines())
    pins=json.loads((ROOT/'checks/adapter-files.json').read_bytes())
    if set(pins)!=scripts|{'blender-workers.txt','BLENDER-SCOPE.md','COPYING-GPL-3.0'}:
        raise ValueError('Incompatible worker inventory')
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/'out'
        for folder,table in [(ROOT,files),(adapter,pins)]:
            for n,h in table.items():
                src=folder/n
                if n in ('README.md','.gitignore','Build.cmd'):continue
                dst=stage/({'checks/original/Build.cmd':'Build.cmd','checks/original/README.md':'README.md','checks/original/gitignore.txt':'.gitignore'}.get(n,n))
                if not src.resolve().is_relative_to(folder) or not dst.resolve().is_relative_to(stage) or src.is_symlink():
                    raise ValueError(n)
                data=src.read_bytes()
                if hashlib.sha256(data).hexdigest()!=h or (dst.exists() and data!=dst.read_bytes()):
                    raise ValueError('Wrong source revision: '+n)
                dst.parent.mkdir(exist_ok=True,parents=True)
                dst.write_bytes(data)
        stage.rename(dest)
    print('Assembled:',len(set(files)|scripts)-3)

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('assemble.py ADAPTER NEW_DIRECTORY')
    assemble(*(Path(n).resolve() for n in sys.argv[1:]))
