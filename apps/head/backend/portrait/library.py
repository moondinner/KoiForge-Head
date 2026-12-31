"""Head edition of koiforge_character.library. A portrait has no body slot."""
import os,json,io,hashlib,shutil,tempfile,uuid,re,math
from pathlib import Path
from PIL import Image,ImageOps,ImageDraw
import numpy as np
HERE=Path(__file__).resolve().parent
def read(f):return json.loads(f.read_text('utf-8-sig'))
PROMPTS=read(HERE/'prompts.json')
def write(f,v):f.write_text(json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False),'utf8')
def fingerprint(v):return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def paths():
    from head_context import project
    return project().inputs.resolve(),project().outputs.resolve()/'character-materials'
def source_dir():return paths()[0]/'KF-Characters'
def name_check(s):
    s=s.strip()
    if not re.fullmatch(r'[\w一-鿿（）() -]{1,48}',s) or s.upper() in {'PRN','CON','NUL','AUX'}:raise ValueError('角色名请使用中文、字母、数字、空格或短横线')
    return s
def role_path(name):
    root=source_dir()
    folder=(root/name_check(name)).resolve()
    if not folder.is_dir() or folder.parent!=root:raise ValueError('角色目录不可用')
    return folder
def inventory(folder):
    files={}
    if folder:
        for f in folder.iterdir():
            if f.suffix.lower() not in ('.png','.jpg','.jpeg','.webp','.json','.glb') or not f.is_file():continue
            if f.resolve().parent!=folder:raise ValueError('素材须保存在所选角色目录')
            if f.stem in files:raise ValueError('同一槽位有多份文件 '+f.stem)
            files[f.stem]=f
    return files
def rgb(f):
    with Image.open(f) as im:
        layer=ImageOps.exif_transpose(im).convert('RGBA')
        bg=Image.new('RGB',layer.size,'white');bg.paste(layer,mask=layer.getchannel('A'))
        return bg
def bbox(image):
    ink=np.asarray(image.convert('RGB')).min(2)<210
    y=np.flatnonzero(ink.sum(1)>=4);x=np.flatnonzero(ink.sum(0)>=4)
    if not len(x) or not len(y) or y[-1]-y[0]<.12*image.height or x[-1]-x[0]<.035*image.width:
        raise ValueError('未检出完整前景，请使用浅色干净背景')
    return int(x[0]),int(y[0]),int(x[-1]+1),int(y[-1]+1)
def contain(im,size):
    layer=ImageOps.contain(im,size,Image.Resampling.LANCZOS)
    out=Image.new('RGB',size,'white')
    out.paste(layer,((size[0]-layer.width)//2,(size[1]-layer.height)//2))
    return out
def grid(images,cols=2,size=(360,360)):
    w,h=size
    tab=Image.new('RGB',(w*cols,h*math.ceil(len(images)/cols)),(223,230,235))
    for i,img in enumerate(images):
        if img:tab.paste(contain(img,(w-2,h-2)),(i%cols*w+1,i//cols*h+1))
    return tab
def tiles(im):
    w,h=im.size
    if min(w,h)<4:raise ValueError('四视图尺寸不足')
    return [im.crop(b) for b in [(0,0,w//2,h//2),(w//2,0,w,h//2),(0,h//2,w//2,h),(w//2,h//2,w,h)]]
SIDES=('front','back','left','right')
HEAD=('face','body','bald','mask','ear','iris','irisCalibration','eyelidL','eyelidR')
def raw_bytes(im):
    buf=io.BytesIO();im.save(buf,'PNG');return buf.getvalue()
def cache_file(root,data,suffix):
    root.mkdir(parents=True,exist_ok=True)
    key=hashlib.sha256(data).hexdigest()
    dest=root/(key+suffix)
    if not dest.exists():
        t=root/(uuid.uuid4().hex+'.tmp');t.write_bytes(data);os.replace(t,dest)
    if sha(dest)!=key:raise ValueError('缓存指纹异常')
    return dest

class Packet:
    def __init__(self,name,folder=None,images=None,settings=None):
        self.name=name_check(name)
        self.inputs,self.root=paths()
        self.inbox=inventory(folder)
        self.baseline=read(self.inbox['origin']) if 'origin' in self.inbox else {}
        self.assets={};self.notes=[];self.pending={};self.settings=settings or {}
        slots=('face',) if images and len(images)==1 else ('face','body')
        if images:
            self.inbox={}
            self.baseline={}
            for k,im in zip(slots,images):self.make(k,im,(),method='正面头像' if len(slots)==1 else '工作流双输入')
        else:
            for key in ('face','body'):
                if key not in self.inbox:raise ValueError('必须提供高清头像 face 和全身 T-Pose 正视图 body')
                self.put(key,self.inbox[key],(),'原始输入')
        if self.hash('face')==self.hash('body'):raise ValueError('头像与全身 T-Pose 不能是同一文件')
        for k in slots:
            if min(rgb(self.path(k)).size)<320:raise ValueError('请使用清晰完整的正面图片 '+k)
        self.pair=fingerprint([self.name,*(self.hash(k) for k in slots)])
    def history(self):
        if 'ref.index' not in self.inbox:return
        meta=read(self.inbox['ref.index'])
        if meta['role']!=self.name or any(meta[k]!=self.hash(k) for k in ('face','body')):
            self.notes.append('旧图册属于其他版本，已跳过');return
        self.use('ref.index',['face','body'])
        for key,item in meta['references'].items():
            if not re.fullmatch(r'ref\.[0-9]+',key) or key not in self.inbox or sha(self.inbox[key])!=item['sha256']:
                raise ValueError('参考档案缺失或指纹不符 '+key)
            self.put(key,self.inbox[key],['ref.index'],'历史参考 · '+item['label'])
        self.notes.append(str(len(meta['references']))+' 张历史参考，仅归档')
    def branch(self):
        from copy import copy
        p=copy(self);p.assets=self.assets.copy();p.notes=self.notes.copy();p.pending=self.pending.copy()
        return p
    def combine(self,other):
        if self.pair!=other.pair:raise ValueError('禁止合并不同角色或不同双输入版本')
        for k,v in other.assets.items():
            if k in self.assets and self.assets[k]['sha256']!=v['sha256']:raise ValueError('分支存在冲突 '+k)
            self.assets[k]=v
        self.notes=list(dict.fromkeys(self.notes+other.notes));self.pending.update(other.pending)
        return self
    def path(self,k):return Path(self.assets[k]['source'])
    def hash(self,k):return self.assets[k]['sha256'] if k in self.assets else None
    def parents(self,keys):return {k:self.hash(k) for k in keys}
    def put(self,k,f,keys,method):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+',k):raise ValueError(k)
        if f.suffix.lower()=='.glb':
            with f.open('rb') as stream:
                header=stream.read(12)
            if header[:4]!=b'glTF' or int.from_bytes(header[8:12],'little')!=f.stat().st_size:raise ValueError('GLB 文件不完整 '+k)
        elif f.suffix.lower()=='.json':read(f)
        else:
            with Image.open(f) as img:img.verify()
        self.assets[k]=dict(source=str(f),sha256=sha(f),parents=self.parents(keys),method=method)
        self.pending.pop(k,None)
    def make(self,k,img,keys,method='本地制作'):
        raw=raw_bytes(img) if isinstance(img,Image.Image) else json.dumps(img,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()
        self.put(k,cache_file(self.root/'_objects',raw,'.png' if isinstance(img,Image.Image) else '.json'),keys,method)
    def use(self,k,keys=()):
        if k in self.assets:return True
        if k not in self.inbox:return False
        if any(not self.hash(n) for n in keys):return False
        f=self.inbox[k];base=self.baseline.get('items',{})
        if k in base and sha(f)==base[k]:
            def changed(n):
                if n in base:return self.hash(n)!=base[n]
                sides=[n+'.'+side for side in SIDES]
                if all(s in base for s in sides):
                    return self.assets[n]['parents']!={s:base[s] for s in sides}
                return False
            if any(changed(n) for n in keys):
                self.notes.append(k+' 的上游已变，跳过旧版');return False
            method='KKM 版本 '+str(self.baseline.get('version',''))
        else:method='本地导入，待核对'
        self.put(k,f,keys,method)
        return True
    def plan(self,k,keys,prompt='',size=None):
        self.pending[k]=dict(inputs=self.parents(keys),missing=[n for n in keys if not self.hash(n)],prompt=prompt,size=size)
    def produce(self,k,keys,prompt,size,refs=None):
        if self.use(k,keys):return True
        self.plan(k,keys,prompt,size)
        if any(not self.hash(n) for n in keys):return False
        if not self.settings.get('generate'):return False
        from .provider import generate
        return generate(self,k,prompt,size,keys,refs or keys)
    def picture(self,*keys,cols=2,size=(360,360)):
        return grid([rgb(self.path(k)) if k in self.assets else None for k in keys],cols,size)
    def verify(self):
        for k,r in self.assets.items():
            if self.hash(k)!=sha(self.path(k)) or self.parents(r['parents'])!=r['parents']:
                raise ValueError('文件或上游已变化，请重新执行 '+k)
    def publish(self):
        self.verify()
        records={k:dict(sha256=v['sha256'],method=v['method'],parents=v['parents'],file='assets/'+k+self.path(k).suffix.lower()) for k,v in self.assets.items()}
        role=self.root/self.name
        role.mkdir(exist_ok=True,parents=True)
        head=[k for k in HEAD if k in self.assets]
        originals=('face','body') if 'body' in head else ('face',)
        if self.pair!=fingerprint([self.name,*(self.hash(k) for k in originals)]):
            raise ValueError('发布原图与所选版本不一致')
        ready=all(k in head for k in ('face','bald','mask'))
        full=ready and any(k in head for k in ('iris','irisCalibration')) and all(k in head for k in ('ear','eyelidL','eyelidR'))
        head_id='CM-'+self.name+'-'+fingerprint(self.parents(head))[:12] if ready else None
        info=dict(schema='KoiForge.character-materials/1',role=self.name,pair=self.pair,files=records,
          tasks=self.pending,notes=self.notes,head_folder=head_id,head_complete=full,review='pending')
        key=fingerprint(info);info['version']=key
        final=role/key[:16]
        if not final.exists():
            with tempfile.TemporaryDirectory(dir=role) as temp:
                td=Path(temp)/'build';(td/'assets').mkdir(parents=True)
                for k,v in records.items():
                    path=td/v['file'];shutil.copyfile(self.path(k),path)
                    if sha(path)!=v['sha256']:raise ValueError('归档期间素材变化 '+k)
                write(td/'manifest.json',info)
                try:td.rename(final)
                except OSError:
                    if not final.is_dir():raise
        if read(final/'manifest.json')!=info:raise ValueError('同名版本冲突')
        for v in records.values():
            if sha(final/v['file'])!=v['sha256']:raise ValueError('归档已变化，保留旧版本并停止')
        if ready:
            root=self.inputs/'KKM-Slider';root.mkdir(exist_ok=True,parents=True)
            dest=root/head_id
            if not dest.exists():
                with tempfile.TemporaryDirectory(dir=self.inputs) as tmp:
                    folder=Path(tmp)/'head';folder.mkdir()
                    for k in head:
                        f=final/records[k]['file']
                        shutil.copyfile(f,folder/f.name)
                    write(folder/'role-source.json',dict(role=self.name,pair=self.pair,inputs=self.parents(head)))
                    try:folder.rename(dest)
                    except OSError:
                        if not dest.is_dir():raise
            for k in head:
                if sha(dest/Path(records[k]['file']).name)!=self.hash(k):raise ValueError('头部交接文件被改动 '+k)
        return final,info
