"""Build a fresh K0.5 native head from a verified lids-stage model."""
from pathlib import Path
import hashlib,json,os,subprocess,sys,re
from targets import extract

here=Path(__file__).resolve().parent
def build(model,out,name,cfg):
    if not re.fullmatch('[a-z0-9_]{1,25}',name):raise ValueError('角色编号无效')
    stage=model.parents[2]
    ref,=list(f for f in stage.glob('face.*') if f.suffix.lower() in ('.png','.jpg','.jpeg','.webp'))
    mask=stage/'mask.png'
    tone=extract(ref,mask)
    tools=here/'tools'
    calibration=stage/'resources/kk_blendshapes_v36/source_channels.npz'
    if not calibration.is_file():
        calibration=here.parents[3]/'runtime/custom_nodes/koiforge_kkm/engine/resources/kk_blendshapes_v36/source_channels.npz'
    if not calibration.is_file():
        raise FileNotFoundError('请先导入本机头模资源并完成形态校准')
    shaders=Path(cfg['shaders'])
    game=Path(cfg['game'])
    bl=cfg['blender']
    py=sys.executable
    env=dict(os.environ,BLENDER_EXE=bl,K05_SHADERS=str(shaders),PYTHONNOUSERSITE='1')
    env.pop('PYTHONPATH',None)
    env.pop('PYTHONHOME',None)
    slug='kf05_'+name+'_a'
    dest=out/name
    dest.mkdir(parents=True)
    (out/'delivery').mkdir(exist_ok=True)
    def run(*args):
        print(args[1:4],flush=True)
        subprocess.run(args,env=env,cwd=dest,check=True,timeout=1800)
    def blender(source,script):
        run(bl,'-b','--factory-startup','--disable-autoexec',source,'-t','8','--python-exit-code','1','-P',here/script,'--',dest)
    def tool(script,*args):
        run(py,'-B','-X','utf8',tools/script,*args)
    blender(model,'bake.py')
    native=dest/'native.blend'
    blender(native,'cover.py')
    transfer=dest/'transfer'
    geo=dest/'geo_a'
    tool('export_kk_head_transfer.py','--blend',native,'--output',transfer,'--blender',bl)
    tool('build_kk_native_head.py','--blend',native,'--game',game,'--blender',bl,'--output',geo,'--slug',slug,'--guid','koiforge.k05.'+name+'.a','--name','KF05 '+name,'--version','0.5.0','--id','705201','--transfer-dir',transfer,'--calibration',calibration)
    gain=max(.85,min(1.0,.955-(tone['rgb'][1]-218)*.075/17))
    tool('kk_head_art.py','--geometry',geo/(slug+'.unity3d'),'--art',transfer/'eyes/source_art.json','--projection-dir',transfer,'--stock',game/'abdata/chara/bo_head_00.unity3d','--shader',shaders/'opaque_shader.bundle','--skin-sat','0.72','--skin-gain',str(round(gain,4)),'--prefix',slug+'_','--output',dest/'tone_a.zipmod','--report',dest/'tone_a.json')
    run(py,'-B','-X','utf8',here/'pack.py',name,out)
    job=dict(source=str(out/'delivery'/('K05_'+name+'.zipmod')),ref=str(ref),mask=str(mask),model=str(model),sha256=hashlib.sha256(model.read_bytes()).hexdigest())
    (out/(name+'.json')).write_text(json.dumps(job),'utf8')
if __name__=='__main__':
    model,out,name,config=sys.argv[1:]
    build(Path(model).resolve(),Path(out).resolve(),name,json.loads(Path(config).read_bytes()))
