"""Two-pass KK fitting. Both previous workflows remain independent."""
import uuid,os,shutil,json
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps

HERE=Path(__file__).resolve().parent
from .. import koiforge_kkm_v2 as n
V2 = HERE.parent / "koiforge_kkm_v2"
s=n.s

WIDTH=HERE
from .. import koiforge_kkm_earless as ear
EAR = HERE.parent / "koiforge_kkm_earless"


def pair(parent,original):
    s.verify(parent)
    s.verify(original)
    n.sources.check_branches(parent['src'],original['src'])
    expected,_=ear.split(ear.input_image(original))
    if not np.array_equal(ear.input_image(parent),expected):
        raise ValueError('无耳预检须来源于同一张分区图')

def run_fit(parent,original,strength,guard):
    pair(parent,original)
    src=parent['src']
    recipe=dict(stage='fit_region',interface=s.digest(V2/'stages.py'),engine=s.core.check_engine(),
                parent=parent['id'],original=original['id'],controller=s.digest(WIDTH/'control.py'),role=src['role'],strength=float(strength),guard=float(guard),
                files={f:s.digest(HERE/f) for f in ('__init__.py','tools/fit_region.py')})
    base=s.root()/'fit_region'
    code=s.ident(recipe)
    index=base/(code+'.json')
    hit=index.exists() and not src.get('force')
    folder=base/(s.read(index)['folder'] if hit else uuid.uuid4().hex[:16])
    packet=dict(src=src,id=code,work=folder,stage='fit',
                trace=parent['trace']+[('fit_region','复用' if hit else '执行')])
    if hit:
        s.verify(packet)
        return packet
    t=s.core.Task(folder)
    t.fork(parent['work'])
    t.engine=HERE
    t.env['KF_CORE_TOOLS']=str(s.core.ENGINE/'tools')
    t.env['KF_WIDTH_DIR']=str(WIDTH)
    ref=t.work/'ears_original.png'
    shutil.copyfile(original['work']/'preflight/regions_prepared.png',ref)
    if s.digest(ref)!=s.read(original['work']/'run.json')['prepared']:raise ValueError('耳部分区副本无效')
    t.call('fit_region','--ear-regions',ref,'--front',t.asset('bald'),'--regions',t.work/'preflight/regions_prepared.png',
           '--out',t.fit,'--fit-method','native-sliders','--strength',strength,'--guard',guard)
    if s.read(t.fit/'fit_report.json')['fit_method']!='native-sliders':raise ValueError('原生拟合未生效')
    files=['head_open_KK.blend','head.blend','neutral_positions.npz','slider_parameters.json',
           'fit_report.json','slider_key_transforms.npz','dual_report.json','face_stage.npz']
    t.record['geometry']={f:s.digest(t.fit/f) for f in files}
    s.dump(t.work/'run.json',t.record)
    listing={f.relative_to(folder).as_posix():s.digest(f) for f in sorted(folder.rglob('*'))
             if f.is_file() and f!=folder/'stage.json' and f.suffix not in ('.log','.pyc')}
    s.dump(folder/'stage.json',dict(id=code,recipe=recipe,files=listing))
    tmp=base/(folder.name+'.tmp')
    s.dump(tmp,dict(folder=folder.name))
    os.replace(tmp,index)
    return packet

def attach(fit,original):
    s.verify(original)
    prev=s.verify(fit)
    checked=Path(s.read(fit['work']/'run.json')['parent'])
    if not checked.resolve().is_relative_to(s.root()):raise ValueError('预检目录越界')
    if prev['recipe']['stage']!='fit_region' or prev['recipe']['original']!=original['id']:raise ValueError('请连接同一角色的 K0.3 拟合与原始预检')
    n.sources.check_branches(fit['src'],original['src'])
    expected,_=ear.split(ear.input_image(original))
    with Image.open(fit['src']['paths']['mask']) as m:
        if not np.array_equal(np.array(m.convert('RGB')),expected):raise ValueError('分区未按原生色板去耳')
    recipe=dict(stage='region_material',parent=fit['id'],texture=original['id'],adapter=s.digest(Path(__file__)),
                engine=s.core.check_engine(),interface=s.digest(V2/'stages.py'))
    code=s.ident(recipe)
    base=s.root()/'region_material'
    index=base/(code+'.json')
    hit=index.exists() and not fit['src'].get('force')
    folder=base/(s.read(index)['folder'] if hit else uuid.uuid4().hex[:16])
    result=dict(src=fit['src'],work=folder,id=code,stage='fit',
                trace=fit['trace']+[('region_material','复用' if hit else '执行')])
    if hit:
        s.verify(result)
        return result
    t=s.core.Task(folder)
    t.fork(fit['work'])
    f=t.fit
    report=s.read(f/'fit_report.json')
    if report['fit_method']!='native-sliders' or any(a[0]=='ears' for a in report['anchors']):
        raise ValueError('仅支持无耳原生滑杆结果')
    if any(s.digest(f/k)!=h for k,h in t.record['geometry'].items()):raise ValueError('原生几何指纹不一致')
    source=folder/'texture_reference'
    source.mkdir()
    regions=source/'regions.png'
    shutil.copyfile(original['work']/'preflight/regions_prepared.png',regions)
    if s.digest(regions)!=s.read(original['work']/'run.json')['prepared']:raise ValueError('贴图分区指纹不符')
    # Generate ONLY the two ear outlines for sampling their original colours.
    guide=source/'guide'
    t.call('fit_kk_neutral','--front',t.asset('bald'),'--regions',regions,'--out',guide,'--guides-only')
    reference=s.read(guide/'fit_report.json')
    if reference['registration']!=report['registration']:raise ValueError('去耳前后配准不同，不能直接复用耳部贴图')
    shutil.copyfile(f/'fit_report.json',f/'geometry_report.json')
    shutil.copyfile(f/'guides.svg',f/'geometry_guides.svg')
    report['texture_inputs']=reference['inputs']
    s.dump(f/'fit_report.json',report)
    paths=ET.parse(f/'guides.svg')
    ears=[el for el in ET.parse(guide/'guides.svg').getroot() if el.get('id','').startswith('ears_')]
    if len(ears)!=2:raise ValueError('原分区中需要两只耳朵供材质采样')
    for el in ears:paths.getroot().append(el)
    paths.write(f/'guides.svg',encoding='utf-8')
    t.record['earless']=dict(raw_fit=str(fit['work']),original_check=str(original['work']),
                              original_mask=original['src']['hashes']['mask'],texture=s.digest(regions),
                              original_report=t.record['geometry']['fit_report.json'])
    for filename in ('fit_report.json','geometry_report.json','guides.svg','geometry_guides.svg'):
        t.record['geometry'][filename]=s.digest(f/filename)
    s.dump(folder/'run.json',t.record)
    listing={p.relative_to(folder).as_posix():s.digest(p) for p in sorted(folder.rglob('*'))
             if p.is_file() and p!=folder/'stage.json' and p.suffix not in ('.log','.pyc')}
    s.dump(folder/'stage.json',dict(id=code,recipe=recipe,files=listing))
    tmp=base/(folder.name+'.tmp')
    s.dump(tmp,dict(folder=folder.name))
    os.replace(tmp,index)
    return result

class EarColor:
    def run(self,fit,original):return (attach(fit,original),)


class RegionFit(n.Fit):
    def run(self,ready,original,strength,jaw_guard):
        if not (.1<=strength<=3 and 0<=jaw_guard<=24):raise ValueError('权重超出范围')
        p=run_fit(ready,original,strength,jaw_guard)
        f=p['work']/'result'
        board=n.sheet([f/('open_'+v+'.png') for v in ('front','oblique','profile')],3)
        params=f/'slider_parameters.json'
        report=f/'dual_report.json'
        info=s.read(report)
        face=info['face']
        jaw=face.get('jaw_reference')
        detail=(f"下颌平均偏差 {jaw['mae_after_px']:.2f} px · 配准图" if jaw and face['selected']=='constrained'
                else f"下颌约束未使用 · {face['selected']}")
        msg=(f"锁定 29 项 · 独立拟合耳部 3 项\n耳部标点误差 {info['ear_error_before_px']:.1f} → {info['ear_error_after_px']:.1f} px\n"
             f"{detail}")
        return n.show(board,p,board,n.image(f/'guides_overlay.jpg'),json.dumps(s.read(params)['slider_values']),
                      str(params),str(n.blend(p)),msg,str(report))

class LashTask(s.core.Task):
    def call(self,script,*args,limit=600):
        if script!='kk_workbench_slider_finish':
            return super().call(script,*args,limit=limit)
        self.env['KF_STOCK_FINISH']=str(self.work/'tools'/(script+'.py'))
        self.record['upper_lash_worker']=s.digest(HERE/'tools/lash_region.py')
        prev=self.engine
        try:
            self.engine=HERE
            return super().call(script,*args,limit=limit)
        finally:self.engine=prev

# This is the private _kf_region_v2 module created above. Other workflows
# retain their own unmodified core.Task class and their own cache recipes.
s.core.Task=LashTask
class RegionTexture(n.Texture):
    def run(self,fit,quality,iris_mode,iris=None,irisCalibration=None):
        if s.verify(fit)['recipe']['stage']!='region_material':raise ValueError('请接入 K0.3 耳部采样结果')
        if iris is not None and irisCalibration is not None:raise ValueError('只接入一种虹膜图')
        q=n.replace(fit,iris=iris,irisCalibration=irisCalibration)
        pair=iris_mode=='双眼校准' or (iris_mode=='自动' and (irisCalibration is not None or 'iris' not in q['src']['paths']))
        if (pair and iris is not None) or (not pair and irisCalibration is not None):raise ValueError('虹膜模式与接入图不符')
        key='irisCalibration' if pair else 'iris'
        workers={f:s.digest(HERE/'tools'/f) for f in ('lash_region.py','root_region.py','kk_workbench_slider_finish.py')}
        p=s.run('texture',q,[key],quality=quality,iris='pair' if pair else 'single',upper_lash=workers)
        f=p['work']/'result'
        report=f/'native_finish_report.json'
        if not s.read(report)['lash_depth'].get('after'):
            raise ValueError('上睫毛超出独立贴合的位移上限，请检查分区或回到 K0.1')
        files=[f/'native_finish/final_pose_review'/(k+'.png') for k in ('neutral','closed','half_mouth','open_mouth')]
        return n.show(n.sheet(files),p,n.sheet(files[:2]),n.sheet(files[2:]),str(n.blend(p)),str(report))
