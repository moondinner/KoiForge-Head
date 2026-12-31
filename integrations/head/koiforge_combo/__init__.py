"""M0 extension. Uses the existing role packet, including its offline and request-budget policies."""
from native_media import image as tensor
import json
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps
from .geometry import classes,resolve,partition,regions
from .eye_regions import eye_openings

PROMPT=Path(__file__).with_name('v2.txt').read_text('utf8').strip()

def pixels(p,k):
    with Image.open(p.path(k)) as im:
        src=ImageOps.exif_transpose(im).convert('RGBA')
        bg=Image.new('RGB',src.size,'white')
        bg.paste(src,mask=src.getchannel('A'))
        return np.asarray(bg)

def check_generated_mask(p):
    """A supplied bald image skips fusion. Keep the generated mask as the original."""
    rgb=pixels(p,'mask')
    ids=classes(rgb)
    fixed,review=eye_openings(ids,rgb)
    if review:
        p.notes.append(review['note'])
        if review['patches']:
            out=rgb.copy()
            out[fixed!=ids]=(0,255,255)
            p.put('maskBase',p.path('mask'),['bald'],p.assets['mask']['method'])
            p.make('mask',Image.fromarray(out),['bald','maskBase'],'眼内细线校正')


def preview(p,*keys):
    return tensor(p.picture(*keys,size=(490,490)))

class V2:
    def run(self,base,v2_prompt,size,v2_image=None):
        p=base.branch()
        if v2_image is not None:
            if v2_image.ndim!=4 or v2_image.shape[0]!=1 or v2_image.shape[3]!=3:
                raise ValueError('V2 需要一张正面光头图')
            p.make('baldV2',Image.fromarray(np.rint(v2_image[0].clip(0,1)*255).astype('u1')),['face'],'工作流 V2 输入')
        else:
            if 'baldV2' in p.inbox and 'combo' in p.inbox:
                bound=json.loads(p.inbox['combo'].read_bytes()).get('inputs',{})
                if bound.get('face')!=p.hash('face'):
                    raise ValueError('本地 V2 属于其他头像，请更换参考图及校准或接入新 V2')
            p.produce('baldV2',['face'],v2_prompt,size)
        return p,preview(p,'bald','baldV2')

class Fusion:
    def run(self,references,alignment,strength,edge_threshold,registration_json):
        p=references.branch()
        keys=['face','bald','mask','baldV2']
        missing=[k for k in keys if not p.hash(k)]
        if missing:
            return (p,None),preview(p,'bald','baldV2')
        params=None
        if alignment=='角色校准优先' and 'combo' in p.inbox:
            config=json.loads(p.inbox['combo'].read_bytes())
            if config['inputs']==p.parents(keys):
                params=config['registration']
            else:
                p.notes.append('原校准与当前素材指纹不同，使用自动定位')
        elif alignment=='手动校准':
            params=json.loads(registration_json)
            if not isinstance(params,dict) or not params:raise ValueError('需要校准参数对象')
        a,b,m=[pixels(p,k) for k in ['bald','baldV2','mask']]
        if a.shape!=m.shape:
            m=np.asarray(Image.fromarray(m).resize((a.shape[1],a.shape[0]),Image.Resampling.NEAREST))
        ids=classes(m)
        for k in [2,3,4,5,6,7]:regions(ids==k,2 if k<5 else 1)
        result,strips,used=resolve(a,b,ids,params,edge_threshold,strength)
        meta=dict(registration=used,alignment=alignment if params else '自动定位',
                  strength=strength,threshold=edge_threshold,inputs=p.parents(keys))
        # Keep registration, V2 fusion and the original two-colour mask unchanged.
        ids,review=eye_openings(ids,m)
        if review:
            meta['eyeOpenings']=review
            p.notes.append(review['note'])
        return (p,(result,strips,ids,meta)),tensor(result)

class Labels:
    def run(self,shape,reuse_details):
        original,solved=shape
        p=original.branch()
        if not solved:
            for k in ['bald','mask']:
                if p.hash(k):p.put(k+'Base',p.path(k),['face'] if k=='bald' else ['baldBase'],'基础参考')
                elif k in p.pending:
                    todo=p.pending[k]
                    p.plan(k+'Base',['face'] if k=='bald' else ['baldBase'],todo.get('prompt',''),todo.get('size'))
                p.assets.pop(k,None)
            p.plan('bald',['baldBase','maskBase','baldV2'])
            p.plan('mask',['bald','maskBase'])
            p.notes.append('组合输入未齐，未发布头部，请补齐基础光头、基础分区与 V2')
            blank=preview(p,'baldBase','baldV2')
            return p,blank,blank
        result,strips,ids,meta=solved
        out=partition(result,ids,strips,meta['threshold'])
        p.put('baldBase',p.path('bald'),['face'],'基础光头')
        p.put('maskBase',p.path('mask'),['baldBase'],'基础分区')
        refs=['baldBase','maskBase','baldV2']
        p.make('comboSettings',meta,refs,'轮廓配准与融合参数')
        p.make('bald',Image.fromarray(result),['face','comboSettings',*refs],'保留颅顶和下颌，融合额颞轮廓')
        p.make('mask',Image.fromarray(out),['bald','maskBase'],'KKM 八色分区')
        # Only transfer accessories from a verified matching base, without
        # disabling Packet.use's normal checks for any other branch.
        baseline=p.baseline.get('items',{})
        if reuse_details and all(baseline.get(k)==original.hash(k) for k in ('face','body','bald','mask')):
            before=original.branch()
            for k in ('iris','irisCalibration','ear','eyelidL','eyelidR'):
                parents=['bald'] if k.startswith('iris') else ['face','bald','mask']
                if k in baseline and before.use(k,parents) and before.hash(k)==baseline[k]:
                    p.put(k,before.path(k),parents+['baldBase','maskBase'],'同源局部图沿用')
        if not reuse_details:
            p.inbox={k:v for k,v in p.inbox.items() if k not in
                     ('iris','irisCalibration','ear','eyelidL','eyelidR')}
        p.notes.append('组合光头与八色分区 · '+meta['alignment'])
        p.verify()
        return p,tensor(out),preview(p,'bald','mask')
