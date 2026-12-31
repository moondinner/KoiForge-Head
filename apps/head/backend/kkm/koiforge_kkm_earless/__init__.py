"""Segregate geometry labels from the ear colour source. Never modify KKM code or fitted meshes."""
import uuid,os,shutil,json
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps

HERE=Path(__file__).resolve().parent
from .. import koiforge_kkm_v2 as n
V2 = HERE.parent / "koiforge_kkm_v2"
s=n.s

# Exact palette, order and nearest-label rule of the pinned KKM preflight.
COLORS=['ffffff','ff80a0','ffff00','00ffff','00ff00','000000','0000ff','ff0000']

def split(rgb):
    ids=np.zeros(rgb.shape[:2],np.uint8)
    best=np.full(ids.shape,3*256**2,np.int32)
    for i,c in enumerate(COLORS):
        col=np.array(list(bytes.fromhex(c)),np.int32)
        d=((rgb-col)**2).sum(2,dtype=np.int32)
        ids[d<best]=i
        np.minimum(d,best,out=best)
    ears=ids==2
    out=rgb.copy()
    out[ears]=255
    return out,ears

def input_image(ready):
    root=ready['work']
    info=s.read(root/'run.json')['inputs']['mask']
    file=root/info['file']
    if s.digest(file)!=ready['src']['hashes']['mask']:raise ValueError('分色图与原预检不一致')
    with Image.open(file) as pic:return np.array(ImageOps.exif_transpose(pic).convert('RGB'))

class RemoveEars:
    def run(self,original):
        s.verify(original)
        out,ears=split(input_image(original))
        if not ears.any():raise ValueError('没有可去除的耳部分区')
        tensor=(out.astype(np.float32)/255.)[None]
        packet=n.replace(dict(src=original['src']),mask=tensor)
        checked=s.run('check',packet,n.CORE)
        prepared=checked['work']/'preflight/regions_prepared.png'
        board=n.sheet([original['src']['paths']['mask'],checked['src']['paths']['mask'],prepared],3)
        checked['ear_source']=original['id']
        return n.show(board,checked,tensor,(np.repeat(ears[:,:,None],3,axis=2).astype(np.float32))[None],
                      f'原分色  /  去耳  /  原生预检\n去除耳标签 {int(ears.sum())} 像素')

def attach(fit,original):
    s.verify(original)
    prev=s.verify(fit)
    checked=Path(s.read(fit['work']/'run.json')['parent'])
    if not checked.resolve().is_relative_to(s.root()):raise ValueError('预检目录越界')
    if prev['recipe']['stage']!='fit':raise ValueError('必须连接 K0 原生拟合')
    n.sources.check_branches(fit['src'],original['src'])
    expected,_=split(input_image(original))
    with Image.open(fit['src']['paths']['mask']) as m:
        if not np.array_equal(np.array(m.convert('RGB')),expected):raise ValueError('分区未按原生色板去耳')
    recipe=dict(stage='ear_material',parent=fit['id'],texture=original['id'],adapter=s.digest(Path(__file__)),
                engine=s.core.check_engine(),interface=s.digest(V2/'stages.py'))
    code=s.ident(recipe)
    base=s.root()/'ear_material'
    index=base/(code+'.json')
    hit=index.exists() and not fit['src'].get('force')
    folder=base/(s.read(index)['folder'] if hit else uuid.uuid4().hex[:16])
    result=dict(src=fit['src'],work=folder,id=code,stage='fit',
                trace=fit['trace']+[('ear_material','复用' if hit else '执行')])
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
