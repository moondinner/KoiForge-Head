"""Offline source gate, standard library only."""
from pathlib import Path
import ast, hashlib, json, subprocess, sys

ROOT=Path(__file__).resolve().parents[1]
ADAPTER=False
def check():
    workers=set((ROOT/'blender-workers.txt').read_text('utf8').splitlines())
    if len(workers)!=37:raise ValueError('Review the Blender inventory')
    given=json.loads((ROOT/'checks/rc1-files.json').read_bytes())
    wanted={n for n in given if n.endswith('.py')}
    if ADAPTER and wanted!=workers:raise ValueError('Worker set mismatch')
    if not ADAPTER and wanted&workers:raise ValueError('Unexpected GPL workers')
    for n,h in given.items():
        p=ROOT/n
        if not p.resolve().is_relative_to(ROOT) or p.is_symlink() or not p.is_file():raise ValueError(n)
        data=p.read_bytes()
        if hashlib.sha256(data).hexdigest()!=h:raise ValueError('RC2 file changed, review before updating inventory: '+n)
        if n not in wanted:continue
        tree=ast.parse(data,filename=n)
        if ADAPTER and b'SPDX-License-Identifier: GPL-3.0-or-later' not in data[:130]:raise ValueError(n)
        blender={'bpy','mathutils','bmesh','bpy_extras'}
        allowed=blender|{'numpy'}|sys.stdlib_module_names|{Path(w).stem for w in workers}
        for node in ast.walk(tree):
            modules=[a.name for a in node.names] if isinstance(node,ast.Import) else [node.module or ''] if isinstance(node,ast.ImportFrom) else []
            for mod in modules:
                name=mod.split('.')[0]
                if (ADAPTER and name not in allowed) or (not ADAPTER and name in blender):raise ValueError((n,mod))
    if (ROOT/'.git').exists():
        raw=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT)
        tracked=set(raw.decode('utf8').split(chr(0)))-{''}
        if set(given)-tracked:raise ValueError('Incomplete Git index')
        for n in tracked:
            p=ROOT/n
            if p.is_symlink() or p.suffix.lower() in {'.exe','.dll','.blend','.pmx','.png','.jpg','.npz','.zip','.unity3d','.bundle','.zipmod','.key','.pem','.log'} or p.name.startswith('.env') or p.name in {'generated-data.json','local.json'} or set(p.parts)&{'vendor','node_modules','workspace','__pycache__'}:raise ValueError(n)
            if p.suffix=='.py' and n not in wanted and not n.startswith('checks/'):raise ValueError(n)
    print('RC2 source inventory OK:',len(given))
if __name__=='__main__':check()
