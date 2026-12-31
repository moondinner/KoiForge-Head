"""Offline ear base and eyelid crops. Reuse the installed KKM production workers."""
from pathlib import Path
import subprocess,tempfile,os,sys,shutil
from .library import HERE,sha,read,fingerprint,write,Image,rgb,bbox
def kkm():
    for pkg in (HERE.parent/'koiforge_kkm',HERE.parents[1]/'kkmNative/koiforge_kkm'):
        if (pkg/'engine/tools/kk_workbench_slider_eyelids.py').is_file():return pkg
    raise ValueError('制作局部底稿需要同目录的 koiforge_kkm 节点包')
def local_drafts(p,want_ear=True):
    if not p.hash('bald') or not p.hash('mask'):
        for k in ('earDraft','lidDraftL','lidDraftR'):p.plan(k,['bald','mask'])
        return
    pkg=kkm();engine=pkg/'engine';tools=engine/'tools'
    cfg=read(pkg/'local.json') if (pkg/'local.json').exists() else {}
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONHOME','PYTHONPATH','VIRTUAL_ENV') and not k.startswith('STB_')}
    for k in ('KK_GAME','KK_PMX_EXPORT','BLENDER_EXE'):
        if k in cfg and not env.get(k):env[k]=cfg[k]
    env.update(PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(tools))
    ids=['bald','mask']
    bald,mask=(p.path(n) for n in ids)
    py=env.get('KOI_HEAD_PYTHON') or cfg.get('PYTHON') or sys.executable
    root=p.root/'_drafts';root.mkdir(parents=True,exist_ok=True)
    for ear in ([False,True] if want_ear else [False]):
        script=HERE/'kk_ear_draft.py' if ear else tools/'kk_workbench_slider_eyelids.py'
        key=fingerprint([p.parents(ids),sha(pkg/'origin.json'),sha(script)])
        target=root/key
        names={'earDraft':'ear_finish/api_reference.png'} if ear else {'lidDraftL':'image_left.png','lidDraftR':'image_right.png'}
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=root) as td:
                out=Path(td)/'draft'
                args=['--front',bald,'--regions',mask,'--out',out] if ear else ['draft',bald,mask,out]
                res=subprocess.run([py,'-B','-X','utf8',script,*args],cwd=engine,env=env,timeout=480,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
                if res.returncode:raise RuntimeError(res.stdout.decode('utf8',errors='replace')[-1400:])
                packed=Path(td)/'ready';packed.mkdir()
                for name,f in names.items():shutil.copyfile(out/f,packed/(name+'.png'))
                report='ear_draft.json' if ear else 'eyelid_draft.json'
                shutil.copyfile(out/report,packed/report)
                write(packed/'check.json',{n:sha(packed/(n+'.png')) for n in names})
                try:packed.rename(target)
                except OSError:
                    if not target.is_dir():raise
        for name,h in read(target/'check.json').items():
            f=target/(name+'.png')
            if sha(f)!=h:raise ValueError('缓存底稿已改动 '+name)
            p.put(name,f,ids,'KKM 本地底稿')
def iris_crop(p):
    import numpy as np
    im=rgb(p.path('bald'));x,y,r,b=bbox(im)
    w,h=r-x,b-y
    if p.hash('mask'):
        labels=np.asarray(rgb(p.path('mask')).resize(im.size,Image.Resampling.NEAREST))
        region=(labels[:,:,0]<90)&(labels[:,:,1]>190)&(labels[:,:,2]>180)
        rows,cols=np.where(region)
        if len(rows)>32 and np.ptp(cols)>w*.2:
            left,right=cols.min(),cols.max()
            center=(rows.min()+rows.max())*.5
            dx=round(w*.145);dy=round(max(h*.13,(right-left+2*dx)*.20))
            box=(max(0,int(left)-dx),max(0,round(center)-dy),min(im.width,int(right)+dx),min(im.height,round(center)+dy))
            return im.crop(box),box
    box=(x,round(y+.42*h),r,round(y+.82*h))
    return im.crop(box),box
