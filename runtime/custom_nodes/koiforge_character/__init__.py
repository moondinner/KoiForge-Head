"""One graph produces all character references. No head or garment build in this graph."""
from native_media import image as tensor
from .library import *
from . import prepare
DIRECT='使用新角色双图'
def as_image(v):
    if v.ndim!=4 or v.shape[0]!=1 or v.shape[3]!=3:raise ValueError('请接入单张 RGB 图片')
    return Image.fromarray(np.rint(v[0].clip(0,1)*255).astype('u1'))
def use_images(src,keys,values):
    p=src.branch()
    for name,t in values.items():
        if t is None:continue
        p.make(name,as_image(t),keys.get(name,[]),'工作流手动替换')
    return p
class Pair:
    def run(self,character,new_name,mode,model,max_requests,batch,portrait=None,tpose=None,include_history=True):
        online=mode=='付费补齐缺图'
        if online and (not batch.strip() or not 1<=max_requests<=24):
            raise ValueError('付费补齐需要手动指定批次名与本批请求上限')
        cfg=dict(generate=online,model=model,cap=max_requests,batch=batch.strip())
        if character==DIRECT:
            if portrait is None or tpose is None or not new_name.strip():
                raise ValueError('新角色请填写角色名称，同时接入高清正面头像和全身正面 T-Pose')
            p=Packet(new_name,images=(as_image(portrait),as_image(tpose)),settings=cfg)
        else:
            if portrait is not None or tpose is not None:raise ValueError('接入新图时请选择“使用新角色双图”，以免混入旧角色')
            p=Packet(character,role_path(character),settings=cfg)
        if include_history:p.history()
        return p,tensor(p.picture('face','body',size=(420,490)))
class Head:
    def run(self,role,bald_prompt,mask_prompt,**values):
        p=use_images(role,{'bald':['face']},{'bald':values.get('bald')})
        if values.get('mask') is not None:
            if not p.hash('bald') and not p.use('bald',['face']):raise ValueError('请同时提供与分区图对齐的光头图')
            p.make('mask',as_image(values['mask']),['bald'],'工作流手动替换')
        p=prepare.head(p,bald_prompt,mask_prompt)
        return p,tensor(p.picture('bald','mask',size=(500,500)))
class Detail:
    def run(self,head,iris_type,prepare_closed,ear_draft,iris_prompt,ear_prompt,lid_prompt,calibration_prompt,closed_prompt,**values):
        if any(v is not None for v in values.values()) and (not head.hash('bald') or not head.hash('mask')):
            raise ValueError('先完成光头和分区，再接入局部贴图')
        p=use_images(head,{k:['face','bald','mask'] if k in ('ear','eyelidL','eyelidR') else ['bald'] for k in values},values)
        dual=iris_type=='双眼校准'
        if dual:iris_prompt=calibration_prompt
        p=prepare.detail(p,iris_prompt,ear_prompt,lid_prompt,iris_type,prepare_closed,ear_draft,closed_prompt)
        return p,tensor(p.picture('eyeStrip','earDraft','lidDraftL','lidDraftR')),tensor(p.picture('irisCalibration' if dual else 'iris','ear','eyelidL','eyelidR'))
class Body:
    def run(self,role,points_json,garment_json,views_prompt,**values):
        p=prepare.body(use_images(role,{'bodyQuad':['body']},values),points_json,views_prompt,garment_json)
        return p,tensor(p.picture('marks','bodyQuad.aligned',size=(390,510)))
class Part:
    def run(self,base,include,gray_prompt,color_prompt,gray_sheet=None,color_sheet=None):
        k=self.part
        p=base.branch()
        ref='face' if k=='hair' else 'body'
        if gray_sheet is not None:p.make(k+'.quad',as_image(gray_sheet),[ref],'工作流手动替换')
        if color_sheet is not None:
            if not p.hash(k+'.quad') and not p.use(k+'.quad',[ref]) and not prepare.assemble(p,k+'.quad',[ref]):
                raise ValueError('请先提供该部件的灰模四视图')
            p.make(k+'.color',as_image(color_sheet),[ref,k+'.quad'],'工作流手动替换')
        p=prepare.part(p,k,gray_prompt,color_prompt,include)
        return p,tensor(p.picture(*[k+'.'+t+'.'+n for t in ['quad','color'] for n in SIDES],cols=4,size=(280,310)))
class Hair(Part):part='hair'
class Top(Part):part='top'
class Bottom(Part):part='bottom'
class Footwear:
    def run(self,role,shoe_pct,sock_pct,**values):
        p=prepare.footwear(use_images(role,{'shoe':['body'],'sock':['body']},values),shoe_pct,sock_pct)
        return p,tensor(p.picture('shoe','sock',size=(560,385)))
class Publish:
    def run(self,head,body,hair,top,bottom,footwear):
        p=head.branch()
        for f in [body,hair,top,bottom,footwear]:p.combine(f)
        folder,info=p.publish()
        counts=str(len(info['files']))+' 项文件'
        status=[p.name+'  ·  '+counts+'  ·  '+info['version'][:12],
          '头部输入  '+(info['head_folder'] or '待准备')+('  ·  贴图齐备' if info['head_complete'] else ''),
          '未完成  '+('、'.join(info['tasks']) or '无必需图缺项')]+info['notes']+['人工复核待进行']
        return str(folder/'manifest.json'),'\n'.join(status)
