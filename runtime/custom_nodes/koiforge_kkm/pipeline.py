"""Local equivalents of the workbench's kk-neutral routes. Workers remain byte-identical."""
from pathlib import Path
import json,os,subprocess,hashlib,shutil,sys,time
from PIL import Image
ROOT=Path(__file__).resolve().parent
ENGINE=ROOT/'engine'
ASSETS=('face','body','bald','mask','iris','ear','eyelidL','eyelidR','irisCalibration')
def sha(f):
    with f.open('rb') as s:
        return hashlib.sha256(s.read()).hexdigest()
def read(f):return json.loads(f.read_text('utf-8-sig'))
def dump(f,obj):f.write_text(json.dumps(obj,indent=2,ensure_ascii=False),'utf8')
def source(folder):
    files={}
    for key in ASSETS:
        candidates=[f for f in folder.iterdir() if f.is_file() and f.stem==key and f.suffix.lower() in {'.png','.webp','.jpg','.jpeg'}]
        if len(candidates)>1:raise ValueError('重复的子素材 '+key)
        if candidates:files[key]=candidates[0]
    required=set(ASSETS[:4])
    if required-files.keys():raise ValueError('缺少 '+', '.join(sorted(required-files.keys())))
    return files
def worker_hashes():
    origin=read(ROOT/'origin.json')
    files=origin['workers']
    marker=ROOT/'generated-data.json'
    if marker.exists():
        data=read(marker)
        if set(data)!={k for k in files if k.startswith(('cache/','resources/'))}:
            raise ValueError('本机模板登记异常')
        mouth='resources/KK_mouth_mapping_v46/mouth_catalog.json'
        if data.get(mouth)==origin.get('native_mouth_sha256') and data.get(mouth):
            files[mouth]=data[mouth]
        for k in data:
            if k.endswith(('weights.json','mouth_catalog.json')) and files[k]!=data[k]:
                raise ValueError('模板绑定不匹配')
        files.update(data)
    return files

def check_engine():
    files=worker_hashes()
    for n,h in files.items():
        if sha(ENGINE/n)!=h:raise RuntimeError('原版 KKM 文件校验失败 '+n)
    return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
def settings():
    config=read(ROOT/'local.json') if (ROOT/'local.json').exists() else {}
    env={k:v for k,v in os.environ.items() if k.upper() not in {'PYTHONHOME','PYTHONPATH','VIRTUAL_ENV'} and not k.upper().startswith('STB_')}
    for key in ['KK_GAME','KK_PMX_EXPORT','BLENDER_EXE']:
        val=env.get(key) or config.get(key)
        if not val or not Path(val).exists():raise RuntimeError('请配置本机路径 '+key)
        env[key]=val
    py=env.get('KOI_HEAD_PYTHON') or config.get('PYTHON') or sys.executable
    env.update(PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    return py,env

class Task:
    def __init__(self,work):
        self.work=work.resolve()
        self.fit=self.work/'result'
        self.py,self.env=settings()
        self.record=dict(snapshot=check_engine(),commands=[])
        self.engine=ENGINE
    def fork(self,parent):
        parent=Path(parent).resolve()
        if not (parent/'run.json').is_file():raise ValueError('缺少上游任务记录')
        self.work.parent.mkdir(exist_ok=True,parents=True)
        shutil.copytree(parent,self.work)
        self.reopen()
        self.record['parent']=str(parent)
        dump(self.work/'run.json',self.record)
    def call(self,script,*args,limit=600):
        cmd=[self.py,'-B','-X','utf8',str(self.engine/'tools'/(script+'.py')),*map(str,args)]
        log=self.work/('%02d-'%(len(self.record['commands'])+1)+script+'.log')
        print(script,*args[:1],flush=True)
        t=time.monotonic()
        with log.open('wb') as stream:
            r=subprocess.run(cmd,cwd=self.engine,env=self.env,stdout=stream,stderr=subprocess.STDOUT,timeout=limit,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.record['commands'].append(dict(script=script,args=cmd[5:],exit=r.returncode,seconds=round(time.monotonic()-t,2)))
        dump(self.work/'run.json',self.record)
        if r.returncode:raise RuntimeError(log.read_text('utf8',errors='replace')[-1400:]+'\n'+str(log))
    def prepare(self,folder):
        incoming=source(folder)
        self.work.mkdir(parents=True,exist_ok=False)
        files={}
        for key,path in incoming.items():
            if path.stat().st_size>16*1024*1024:raise ValueError('素材超过 16 MB '+key)
            with Image.open(path) as im:
                if im.format not in ('PNG','JPEG','WEBP'):raise ValueError('素材格式异常 '+key)
                im.verify()
            dest=self.work/path.name
            shutil.copyfile(path,dest)
            files[key]=dest
        self.record['inputs']={key:dict(file=f.name,sha256=sha(f)) for key,f in files.items()}
        pre=self.work/'preflight'
        self.call('kk_input_preflight','--front',files['bald'],'--regions',files['mask'],'--out',pre)
        info=read(pre/'input_preflight.json')
        if not (info['source_front_sha256']==sha(files['bald']) and info['source_regions_sha256']==sha(files['mask'])
                and info['head_clipping_guard_retained']):raise ValueError('KKM 预检来源或头顶保护异常')
        self.record['prepared']=sha(pre/'regions_prepared.png')
        dump(self.work/'run.json',self.record)
    def reopen(self):
        rec=read(self.work/'run.json')
        if rec['snapshot']!=self.record['snapshot']:raise ValueError('KKM 版本发生变化，请重跑')
        for item in rec['inputs'].values():
            if sha(self.work/item['file'])!=item['sha256']:raise ValueError('素材已变化，请重跑')
        if sha(self.work/'preflight/regions_prepared.png')!=rec['prepared']:raise ValueError('预检图已变化')
        self.record=rec
    def asset(self,key):return self.work/self.record['inputs'][key]['file']
    def shape(self):
        self.reopen()
        f=self.fit
        self.call('fit_kk_neutral','--front',self.asset('bald'),'--regions',self.work/'preflight/regions_prepared.png',
                  '--out',f,'--fit-method','native-sliders')
        if read(f/'fit_report.json')['fit_method']!='native-sliders':raise ValueError('原生拟合未生效')
        self.record['geometry']={file:sha(f/file) for file in ['head_open_KK.blend','head.blend','neutral_positions.npz','slider_parameters.json','fit_report.json','slider_key_transforms.npz']}
        dump(self.work/'run.json',self.record)
    def finish(self,quality='standard',mode='complete',pair=False):
        self.reopen()
        f=self.fit
        if quality not in ('relaxed','standard','strict') or mode not in ('complete','texture'):raise ValueError('请选择精度与制作范围')
        for name,h in self.record['geometry'].items():
            if sha(f/name)!=h:raise ValueError('拟合产物已变化 '+name)
        keys=self.record['inputs'].keys()
        iris='irisCalibration' if pair else 'iris'
        required={iris}|({'eyelidL','eyelidR'} if mode=='complete' else set())
        if required-keys:raise ValueError('缺少素材 '+', '.join(sorted(required-keys)))
        # The workbench requires texture sources inside its root. Give this run its
        # own byte-identical snapshot, so ComfyUI owns every writable path.
        for rel,h in worker_hashes().items():
            dst=self.work/rel
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(ENGINE/rel,dst)
            if sha(dst)!=h:raise ValueError('工作副本不一致 '+rel)
        self.engine=self.work
        self.record.update(quality=quality,mode=mode,iris=iris)
        self.call('kk_workbench_slider_finish',f,'--quality',quality,'--iris',self.asset(iris),*(['--iris-pair'] if pair else []),limit=1200)
        model=f/'native_textured.blend'
        if mode=='complete':
            self.call('kk_workbench_slider_ears','prepare',f)
            self.call('kk_workbench_slider_ears','bake',f,*(['--art',self.asset('ear')] if 'ear' in keys else []))
            model=f/'ear_finish'/('api_baked' if 'ear' in keys else 'reference_only')/'head_ear_textured.blend'
            lids=f/'eyelid_finish'
            self.call('kk_workbench_slider_eyelids','prepare',f,lids,model)
            self.call('kk_workbench_slider_eyelids','bake',f,lids,model,self.asset('eyelidL'),self.asset('eyelidR'))
            model=lids/'head_lower_eyelids.blend'
        wb=dict(method='native-sliders',nativeTrial=False,model=model.relative_to(f).as_posix(),report='native_finish_report.json')
        if mode=='complete':
            wb.update(earReport='ear_finish/report.json',eyelidReport='eyelid_finish/report.json',eyelidBase=('ear_finish/api_baked/' if 'ear' in keys else 'ear_finish/reference_only/')+'head_ear_textured.blend')
        dump(f/'workbench-result.json',wb)
        self.record.update(model=model.relative_to(self.work).as_posix(),model_sha256=sha(model))
        dump(self.work/'run.json',self.record)
        print(model,flush=True)
if __name__=='__main__':
    job=Task(Path(sys.argv[2]))
    job.prepare(Path(sys.argv[1]))
    job.shape()
    job.finish(sys.argv[3])
