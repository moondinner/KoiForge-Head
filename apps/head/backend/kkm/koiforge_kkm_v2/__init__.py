"""Native head operations for the KKM workers."""
from head_context import Result, MissingInput
import json,io,os,uuid
from pathlib import Path
from PIL import Image,ImageOps
import numpy as np
from . import sources,stages as s

CORE=sources.REQUIRED
END={'原生灰模':'fit','眉睫与表情':'texture','含侧耳':'ears','完整头部':'lids'}
def image(f):
    with Image.open(f) as im:
        return (np.array(ImageOps.exif_transpose(im).convert('RGB'),dtype=np.float32)/255.)[None]
def sheet(paths,n=2,size=440):
    w,h=(size,size) if isinstance(size,int) else size
    out=Image.new('RGB',(n*w,((len(paths)+n-1)//n)*h),'#f8fafb')
    for i,f in enumerate(paths):
        with Image.open(f) as im:
            tile=ImageOps.contain(ImageOps.exif_transpose(im).convert('RGBA'),(w-2,h-2),Image.Resampling.LANCZOS)
            out.paste(tile,(i%n*w+(w-tile.width)//2,i//n*h+(h-tile.height)//2),tile)
    return (np.array(out,dtype=np.float32)/255.)[None]
def show(preview,*result):
    return Result(result, preview=preview)
def replace(parent,**items):
    src=parent['src'].copy()
    src['paths']=src['paths'].copy()
    src['hashes']=src['hashes'].copy()
    for k,v in items.items():
        if v is None:continue
        if v.ndim!=4 or v.shape[0]!=1 or v.shape[3]!=3:raise ValueError(k+' 需要一张 RGB 图像')
        pixels=v[0]
        if not np.isfinite(pixels).all():raise ValueError('输入像素异常 '+k)
        buf=io.BytesIO()
        Image.fromarray(np.rint(pixels.clip(0,1)*255).astype('uint8')).save(buf,'PNG')
        data=buf.getvalue()
        folder=s.root()/'images'
        folder.mkdir(exist_ok=True,parents=True)
        import hashlib
        sha=hashlib.sha256(data).hexdigest()
        f=folder/(sha+'.png')
        if not f.exists():
            tmp=folder/uuid.uuid4().hex
            tmp.write_bytes(data)
            os.replace(tmp,f)
        if s.digest(f)!=sha:raise ValueError('接入图像快照异常 '+k)
        src['paths'][k]=f
        src['hashes'][k]=sha
    return {**parent,'src':src}
def blend(packet):
    if packet['stage']=='fit':return packet['work']/'result/head_open_KK.blend'
    return packet['work']/s.read(packet['work']/'run.json')['model']
class Source:
    def run(self,selection,cache,role_name,manifest='',**imgs):
        src=sources.load(selection,manifest)
        direct=src['kind']=='direct'
        if direct:
            if not role_name.strip():raise ValueError('请填写新角色名称')
            src['role']=role_name.strip()
        elif any(imgs.get(k) is not None for k in CORE):
            raise ValueError('更换角色请选直接接图。测试同角色分色时请接入节点 02。')
        src['force']=cache=='全部重新执行'
        packet=replace(dict(src=src),**imgs)
        src=packet['src']
        missing=[k for k in sources.core_slots(src) if k not in src['paths']]
        if missing:raise ValueError('缺少输入 '+', '.join(missing))
        if src['hashes']['face']==src['hashes'].get('body'):raise ValueError('头像与全身图重复')
        if direct:src['version']=s.ident(src['hashes'])
        a,b=src['paths']['face'],src['paths'].get('body')
        label=src['role']+' · '+src['version'][:16]
        if b is None:
            return show(sheet([a],1),packet,image(a),MissingInput('当前 M0 发布没有全身图'),label)
        return show(sheet([a,b]),packet,image(a),image(b),label)

class Check:
    def run(self,source,bald=None,mask=None):
        if bald is not None and mask is None:raise ValueError('更换光头时请同时提供对齐的五官分色')
        p=replace(source,bald=bald,mask=mask)
        if bald is not None or mask is not None:
            for key in set(p['src']['paths'])-set(CORE):
                for field in ('paths','hashes'):p['src'][field].pop(key,None)
        p=s.run('check',p,CORE)
        a=p['src']['paths']['bald'];b=p['work']/'preflight/regions_prepared.png'
        return show(sheet([a,b]),p,image(a),image(b),str(b.parent/'input_preflight.json'))

class Fit:
    def run(self,ready):
        p=s.run('fit',ready);f=p['work']/'result'
        board=sheet([f/('open_'+v+'.png') for v in ('front','oblique','profile')],3)
        params=f/'slider_parameters.json'
        return show(board,p,board,image(f/'guides_overlay.jpg'),json.dumps(s.read(params)['slider_values']),str(params),str(blend(p)))

class Texture:
    def run(self,fit,quality,iris_mode,iris=None,irisCalibration=None):
        if iris is not None and irisCalibration is not None:raise ValueError('只接入一种虹膜图')
        q=replace(fit,iris=iris,irisCalibration=irisCalibration)
        pair=iris_mode=='双眼校准' or (iris_mode=='自动' and (irisCalibration is not None or 'iris' not in q['src']['paths']))
        if (pair and iris is not None) or (not pair and irisCalibration is not None):raise ValueError('虹膜模式与接入图不符')
        key='irisCalibration' if pair else 'iris'
        p=s.run('texture',q,[key],quality=quality,iris='pair' if pair else 'single')
        f=p['work']/'result';poses=f/'native_finish/final_pose_review'
        files=[poses/(k+'.png') for k in ('neutral','closed','half_mouth','open_mouth')]
        return show(sheet(files),p,sheet(files[:2]),sheet(files[2:]),str(blend(p)),str(f/'native_finish_report.json'))

class EarDraft:
    def run(self,texture):
        p=s.run('ear_draft',texture);f=p['work']/'result/ear_finish'
        ref=f/'api_reference.png'
        return show(sheet([ref],1),p,image(ref),str(f/'prepare.json'))

class Ears:
    def run(self,ear_draft,art_mode,ear=None):
        if ear is not None and art_mode=='仅参考色':raise ValueError('仅参考色模式请断开补绘图')
        q=replace(ear_draft,ear=ear)
        art=art_mode=='使用补绘' or (art_mode=='自动' and 'ear' in q['src']['paths'])
        p=s.run('ears',q,['ear'] if art else [])
        f=p['work']/'result/ear_finish'
        board=sheet([blend(p).parent/('after_'+s+'.png') for s in ('0','35','65')],3)
        return show(board,p,board,str(blend(p)),str(f/'report.json'))

class LidDraft:
    def run(self,ears):
        p=s.run('lid_draft',ears);f=p['work']/'result/eyelid_finish'
        a,b=f/'image_left.png',f/'image_right.png'
        return show(sheet([a,b],2,(520,280)),p,image(a),image(b),str(f/'prepare.json'))

class Lids:
    def run(self,lid_draft,eyelidL=None,eyelidR=None):
        p=s.run('lids',replace(lid_draft,eyelidL=eyelidL,eyelidR=eyelidR),['eyelidL','eyelidR'])
        f=p['work']/'result/eyelid_finish'
        a,b=f/'open.png',f/'closed.png'
        return show(sheet([a,b],2,600),p,image(a),image(b),str(blend(p)),str(f/'report.json'))

class Output:
    def check_lazy_status(self,target,**kw):
        k=END[target]
        return [] if kw.get(k) is not None else [k]
    def run(self,target,**kw):
        k=END[target];packet=kw.get(k)
        if not packet or packet['stage']!=k:raise ValueError('请连接目标阶段 '+target)
        s.verify(packet)
        src=packet['src'];w=packet['work'];f=w/'result'
        record=s.read(w/'run.json')
        path=blend(packet)
        params=f/'slider_parameters.json'
        stats=s.read(params)
        rows=['角色  '+src['role']+'   '+src['version'][:16],'输出  '+target,
              '原生滑杆  '+str(len(stats['slider_values']))+' 项    到达边界  '+str(len(stats['at_limit']))+' 项']
        if k!='fit':
            report=s.read(f/'native_finish_report.json')
            rows+=['眼部精度  '+record['quality']+'    虹膜  '+record['iris'],'颈口保持  '+('通过' if report['neck']['unchanged'] else '待核对')]
            rows+=report.get('warnings',[])
        rows+=['本次执行  '+' / '.join(v for v,flag in packet['trace'] if flag=='执行') if any(flag=='执行' for v,flag in packet['trace']) else '本次复用所有已核对阶段','视觉与游戏验收待进行']
        info=dict(schema='KoiForge.kkm-head/2',stage=k,role=src['role'],version=src['version'],
                  model=str(path),sha256=s.digest(path),parameters=str(params),record=str(w/'run.json'),
                  inputs=record['inputs'],review='pending',summary=rows)
        dest=s.root()/'deliveries';dest.mkdir(exist_ok=True,parents=True)
        meta=dest/(uuid.uuid4().hex[:16]+'.json')
        s.dump(meta,info)
        return Result((str(path),str(meta),str(params),'\n'.join(rows)), text=rows[0])

class Inspect:
    def run(self,fit,slider_id,decimals):
        s.verify(fit)
        stats=s.read(fit['work']/'result/slider_parameters.json')
        values,rest=stats['slider_values'],stats['rest_values']
        limits={str(i) for i in stats['at_limit']}
        if slider_id not in values:raise ValueError('本次拟合没有求解该项，请选择其他编号')
        rows=['选中  '+slider_id+'     * 到达原生边界','编号     初始值       解算值']
        for key in sorted(values,key=int):
            rows.append(f'{int(key):02d}       {rest[key]:.{decimals}f}       {values[key]:.{decimals}f}'+('  *' if key in limits else ''))
        return '\n'.join(rows),float(values[slider_id]),float(rest[slider_id]),slider_id in limits
