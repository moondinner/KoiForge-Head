from pathlib import Path
import hashlib,json,os,shutil,subprocess,sys,zipfile

def build(root,game,pmx,work,dest):
    engine=root/'runtime/custom_nodes/koiforge_kkm/engine'
    env=dict(os.environ,KK_GAME=str(game),KK_PMX_EXPORT=str(pmx),PYTHONNOUSERSITE='1')
    native = pmx == work/'native'
    game_files=['abdata/chara/bo_head_00.unity3d','abdata/chara/bo_head_50.unity3d','abdata/list/customshape.unity3d']
    from portable_resources import PMX, STOCK
    if native:
        game_files = [n.removeprefix('game/') for n in STOCK]
    legacy = [] if native else ['KK_BlendShapeInfo.json','KK_ChaFileCustomFace.json']+[n[4:] for n in PMX]
    for folder,files in [(game,game_files),(pmx,legacy)]:
        for n in files:
            if not (folder/n).is_file():raise ValueError('缺少 '+n)
    tools=work/'tools'
    tools.mkdir(parents=True)
    if not native:
        shutil.copytree(root/"third_party/pymeshio",tools/"pymeshio",ignore=shutil.ignore_patterns("__pycache__"))
    for p in (engine/'tools').glob('*.py'):
        shutil.copyfile(p,tools/p.name)
    for p in (root/'template_tools').glob('*.py'):
        shutil.copyfile(p,tools/p.name)
    (work/'output/kk_runtime_interface').mkdir(parents=True)
    def run(name):
        print(name,flush=True)
        subprocess.run([sys.executable,'-B','-E','-s','-X','utf8',str(tools/name)],cwd=work,env=env,check=True,timeout=300)
    steps = ('native_head',) if native else ('inspect_kk_native_v34','prepare_kk_blendshapes_v36')
    for n in steps + ('inspect_KK_pattern_bindings','build_KK_mouth_catalog_v46'):
        run(n+'.py')
    resources=work/'resources'
    (work/'output').rename(resources)
    for n in ('kk_head_alignment_v34/native_inspection.json','kk_blendshapes_v36/source_manifest.json'):
        p=resources/n
        d=json.loads(p.read_bytes())
        d['source']='native' if native else 'pmx'
        for item in d.get('native_bundles',[]):
            item['path']='game/abdata/chara/'+Path(item['path']).name
        p.write_bytes(json.dumps(d,ensure_ascii=False,indent=2).encode())
    (tools/'make_cache.py').write_text("from kk_neutral_template import ROOT,template\ntemplate(ROOT/'cache/kk_neutral_template_v01')\n",'utf8')
    run('make_cache.py')
    manifest=work/'cache/kk_neutral_template_v01/manifest.json'
    manifest.write_bytes(json.dumps(json.loads(manifest.read_bytes()),ensure_ascii=False,indent=2).encode())
    origin=json.loads((engine.parent/'origin.json').read_bytes())
    pins=origin['workers']
    if native:
        pins['resources/KK_mouth_mapping_v46/mouth_catalog.json']=origin['native_mouth_sha256']
    files={k:v for k,v in pins.items() if k.startswith(('resources/','cache/'))}
    data=json.loads((resources/'kk_blendshapes_v36/source_manifest.json').read_bytes())
    schema=[{k:r[k] for k in ('name','prefix','vertices','channels')} for r in data['renderers']]
    if hashlib.sha256(json.dumps(schema,sort_keys=True).encode()).hexdigest()!='9f1220df1ec19699fa617407115ec695f65f9bfa9895767a184695c6182a22e1':
        raise ValueError('网格或表情通道不匹配')
    import numpy as np
    with np.load(resources/'kk_blendshapes_v36/source_channels.npz',allow_pickle=False) as arrays:
        for key in arrays:
            if not np.isfinite(arrays[key]).all():raise ValueError('网格数据异常 '+key)
    for k,h in files.items():
        if k.endswith(('weights.json','mouth_catalog.json')) and hashlib.sha256((work/k).read_bytes()).hexdigest()!=h:
            raise ValueError('蒙皮或口型映射不匹配 '+k)
    with zipfile.ZipFile(dest,'x',8) as z:
        for k in files:z.write(work/k,k)

if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    build(Path(__file__).resolve().parent,*[Path(s).resolve() for s in sys.argv[1:]])

