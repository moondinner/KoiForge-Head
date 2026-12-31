"""Validate separate source sets and export reviewable source packages."""
import ast, sys, zipfile
from pathlib import Path
from build import ROOT, literal, sha

def verify():
    names=(ROOT/'sources.txt').read_text('utf8').splitlines()
    workers=set((ROOT/'blender-workers.txt').read_text('utf8').splitlines())
    if not workers or not workers<=set(names) or len(names)!=len(set(names)):
        raise ValueError('Invalid worker list')
    allowed={Path(n).stem for n in workers}|{'bpy','bmesh','bpy_extras','mathutils','numpy'}|sys.stdlib_module_names
    for n in names:
        path=literal(ROOT,n)
        if not n.endswith('.py'):continue
        data=path.read_bytes()
        if (b'SPDX-License-Identifier: GPL-3.0-or-later' in data[:130]) != (n in workers):
            raise ValueError('License mismatch '+n)
        tree=ast.parse(data)
        for node in ast.walk(tree):
            if isinstance(node,ast.ImportFrom):
                mods=[node.module or '']
            elif isinstance(node,ast.Import):
                mods=[a.name for a in node.names]
            else:continue
            for mod in mods:
                m=mod.split('.')[0]
                if n in workers and m not in allowed:
                    raise ValueError(f'{n} imports {mod}')
                if n not in workers and (m in {'bpy','mathutils','bmesh','bpy_extras'} or
                    (mod.split('.')[-1] in {Path(w).stem for w in workers} and mod!='apps.head.backend.lash_region')):
                    raise ValueError(f'{n} imports {mod}')
    return set(names),workers

def export():
    names,workers=verify()
    names.update(['.gitignore','Build.cmd','build.py','community_export.py','sources.txt','dependencies.json'])
    out=ROOT/'dist'
    out.mkdir(exist_ok=True)
    for title,files in [('MIT',names-workers),('Blender-GPL',workers|{'COPYING-GPL-3.0','blender-workers.txt','BLENDER-SCOPE.md'})]:
        archive=out/(title+'-source.zip')
        with zipfile.ZipFile(archive,'w',8) as z:
            for n in sorted(files):
                p=literal(ROOT,n)
                if p.suffix.lower() in {'.exe','.blend','.zip','.dll','.npz','.pmx'} or n.startswith(('vendor/','dist/')):
                    raise ValueError(n)
                z.write(p,'HeadBuild/'+n)
        with zipfile.ZipFile(archive) as z:
            if z.testzip():raise ValueError(archive)
        print(archive.name,len(files),sha(archive))
if __name__=='__main__':
    export()
