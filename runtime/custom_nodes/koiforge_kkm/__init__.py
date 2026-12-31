"""KKM production operations for head materials and sliders."""
from pathlib import Path
import uuid,json,hashlib
import numpy as np
from PIL import Image, ImageOps
from .pipeline import Task,source,read,sha,check_engine
def inputs():
    from head_context import project
    return (project().inputs/'KKM-Slider').resolve()
def job(stage):
    from head_context import project
    return Task(project().outputs/'kkm'/stage/uuid.uuid4().hex[:16])
def resolve(character):
    path=(inputs()/character).resolve()
    if not path.is_dir() or path.parent!=inputs():raise ValueError('请选择 input/KKM-Slider 下的角色素材目录')
    return path
def row(paths,n,px=440):
    board=Image.new('RGB',(px*n,px*((len(paths)+n-1)//n)),(240,241,244))
    for i,p in enumerate(paths):
        with Image.open(p) as f:
            view=ImageOps.contain(f.convert('RGBA'),(px,px),Image.Resampling.LANCZOS)
            board.paste(view,(px*(i%n)+(px-view.width)//2,px*(i//n)+(px-view.height)//2),view)
    return (np.array(board,dtype='f')/255)[None]

class Material:
    def run(self,character):
        t=job('inputs')
        t.prepare(resolve(character))
        aset=t.record['inputs']
        extra=[k for k in ('iris','irisCalibration','ear','eyelidL','eyelidR') if k in aset]
        return str(t.work),row([t.asset('face'),t.asset('body')],2),row([t.asset('bald'),t.work/'preflight/regions_prepared.png'],2),('预检通过 · '+character+'\n已备贴图  '+', '.join(extra))
class Shape:
    def run(self,assets):
        t=job('fit')
        t.fork(assets)
        t.shape()
        f=t.fit
        params=read(f/'slider_parameters.json')
        text=f"{len(params['slider_values'])} 项原生滑杆 · 到达边界 {len(params['at_limit'])} 项\n"+str(f/'head_open_KK.blend')
        return str(t.work),row([f/'guides_overlay.jpg'],1,660),row([f/('open_'+i+'.png') for i in ('front','oblique','profile')],3),text
class Finish:
    def run(self,fit,quality,mode,iris):
        t=job('full')
        t.fork(fit)
        t.finish(quality,mode,iris=='pair')
        f=t.fit
        poses=f/'native_finish/final_pose_review'
        if mode=='complete':
            eyelids=f/'eyelid_finish'
            ear=f/'ear_finish'/('api_baked' if 'ear' in t.record['inputs'] else 'reference_only')
            main=row([eyelids/'open.png',eyelids/'closed.png'],2,600)
            views=row([ear/('after_'+i+'.png') for i in ('0','35','65')],3)
        else:
            main=row([poses/'neutral.png',poses/'closed.png'],2,600)
            views=row([f/'native_finish/texture/skin'/(i+'.png') for i in ('front','oblique','profile')],3)
        mouth=row([poses/'half_mouth.png',poses/'open_mouth.png'],2)
        status=str(t.work/t.record['model'])+'\n'+str(f/'native_finish_report.json')
        return main,views,mouth,status
