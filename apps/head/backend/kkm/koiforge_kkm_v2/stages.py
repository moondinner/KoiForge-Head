"""Interface layer only: run the pinned KKM workers, one native boundary per result."""
from pathlib import Path
import hashlib, json, os, shutil, tempfile, uuid
from . import sources
HERE=Path(__file__).resolve().parent
CORE = HERE.parent / "koiforge_kkm"
def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def ident(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
if digest(CORE/'pipeline.py')!='ca5c41af58664eed03fef5b4541d5836bf72fe89ef2c250d5ef5ec79f54442a5':
    raise ImportError('KKM 原生接口版本不匹配')
if digest(CORE/'origin.json')!='41d1d96b07967a469236073dd959812df88921e4e0073cdc1fd1e2d143387333':
    raise ImportError('KKM 原生算法清单不匹配')
from ..koiforge_kkm import pipeline as core
read,dump=core.read,core.dump

def root():
    from head_context import project
    return project().outputs.resolve()/'kkm-v2'

def verify(packet):
    folder=packet['work']
    if not folder.resolve().is_relative_to(root()):raise ValueError('阶段目录越界')
    index=read(folder/'stage.json')
    if index['id']!=packet['id'] or ident(index['recipe'])!=index['id']:
        raise ValueError('阶段版本不一致，请重新运行')
    for name,h in index['files'].items():
        f=folder/name
        if not f.resolve().is_relative_to(folder) or not f.is_file() or digest(f)!=h:
            raise ValueError('上游文件有变动，请重跑对应阶段 '+name)
    return index

def input_copy(task,items,hashes):
    for key,f in items.items():
        if key not in core.ASSETS or f.stat().st_size>16*1024*1024:raise ValueError('输入类型或大小不符 '+key)
        with core.Image.open(f) as img:
            if img.format not in ('PNG','JPEG','WEBP'):raise ValueError('不支持的图像 '+key)
            img.verify()
        dest=task.work/(key+f.suffix.lower())
        shutil.copyfile(f,dest)
        if digest(dest)!=hashes[key]:raise ValueError('拷贝期间输入变化 '+key)
        task.record['inputs'][key]=dict(file=dest.name,sha256=hashes[key])
    dump(task.work/'run.json',task.record)

def model_record(t,model,stage):
    f=t.fit
    t.record.update(model=model.relative_to(t.work).as_posix(),model_sha256=digest(model))
    meta=read(f/'workbench-result.json')
    meta.update(model=model.relative_to(f).as_posix(),earReport='ear_finish/report.json')
    if stage=='lids':
        meta.update(eyelidReport='eyelid_finish/report.json',eyelidBase=t.record['earBase'])
        t.record['mode']='complete'
    dump(f/'workbench-result.json',meta)
    dump(t.work/'run.json',t.record)

def prepare_portrait(t,files,hashes):
    # The pinned 1.0 directory reader requires four slots. Keep its native
    # preflight worker and provenance checks, copying only real M0 inputs.
    t.work.mkdir(parents=True,exist_ok=False)
    t.record['inputs']={}
    input_copy(t,files,hashes)
    pre=t.work/'preflight'
    t.call('kk_input_preflight','--front',t.asset('bald'),'--regions',t.asset('mask'),'--out',pre)
    info=read(pre/'input_preflight.json')
    if (info['source_front_sha256']!=hashes['bald'] or info['source_regions_sha256']!=hashes['mask']
            or not info['head_clipping_guard_retained']):
        raise ValueError('KKM 预检来源或头顶保护异常')
    t.record['prepared']=digest(pre/'regions_prepared.png')
    dump(t.work/'run.json',t.record)

def execute(stage,t,parent,files,hashes,opt):
    if stage=='check':
        if 'body' not in files:
            prepare_portrait(t,files,hashes)
            return
        t.work.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=t.work.parent) as tmp:
            for k,f in files.items():shutil.copyfile(f,Path(tmp)/(k+f.suffix.lower()))
            t.prepare(Path(tmp))
        if {k:v['sha256'] for k,v in t.record['inputs'].items()}!=hashes:raise ValueError('预检中原图已变化')
        return
    t.fork(parent['work'])
    if files:input_copy(t,files,hashes)
    if stage=='fit':
        t.shape()
        return
    if stage=='texture':
        t.finish(opt['quality'],'texture',opt['iris']=='pair')
        return
    t.engine=t.work
    f=t.fit
    if stage=='ear_draft':
        t.call('kk_workbench_slider_ears','prepare',f)
    elif stage=='ears':
        t.call('kk_workbench_slider_ears','bake',f,*(['--art',t.asset('ear')] if files else []))
        base='ear_finish/'+('api_baked' if files else 'reference_only')+'/head_ear_textured.blend'
        t.record['earBase']=base
        model_record(t,f/base,stage)
    elif stage in ('lid_draft','lids'):
        lids=f/'eyelid_finish'
        model=f/t.record['earBase']
        if stage=='lid_draft':t.call('kk_workbench_slider_eyelids','prepare',f,lids,model)
        else:
            t.call('kk_workbench_slider_eyelids','bake',f,lids,model,t.asset('eyelidL'),t.asset('eyelidR'))
            from . import eye_detail
            eye_detail.finish(t,lids)
            model_record(t,lids/'head_lower_eyelids.blend',stage)
    else:raise ValueError(stage)

def run(stage,parent,keys=(),**options):
    src=parent['src']
    if 'work' in parent:verify(parent)
    if stage=='check':
        keys=sources.core_slots(src)
    missing=[k for k in keys if k not in src['paths']]
    if missing:raise ValueError('请在 M0 补齐或直接接图 '+', '.join(missing))
    files={k:src['paths'][k] for k in keys}
    hashes={k:src['hashes'][k] for k in keys}
    for k,f in files.items():
        if digest(f)!=hashes[k]:raise ValueError('源图已变化，请刷新并重跑 '+k)
    recipe=dict(stage=stage,interface=digest(Path(__file__)),engine=core.check_engine(),options=options,
                parent=parent.get('id'),files=hashes,role=src['role'])
    if stage=='lids':
        from . import eye_detail
        recipe['eyeDetail']=eye_detail.version()
    code=ident(recipe)
    base=root()/stage
    index=base/(code+'.json')
    hit=index.exists() and not src.get('force')
    if hit:
        folder=base/read(index)['folder']
    else:folder=base/uuid.uuid4().hex[:16]
    packet=dict(src=src,id=code,work=folder,stage=stage,trace=parent.get('trace',[])+[(stage,'复用' if hit else '执行')])
    if hit:
        verify(packet)
    else:
        t=core.Task(folder)
        execute(stage,t,parent,files,hashes,options)
        # The engine copy is checked before reuse. A failed attempt never becomes a cache hit.
        listing={f.relative_to(folder).as_posix():digest(f) for f in sorted(folder.rglob('*'))
                 if f.is_file() and f!=folder/'stage.json' and f.suffix not in ('.log','.pyc')}
        dump(folder/'stage.json',dict(id=code,recipe=recipe,files=listing))
        tmp=base/(folder.name+'.tmp')
        dump(tmp,dict(folder=folder.name))
        os.replace(tmp,index)
    print('KKM V2',stage,packet['trace'][-1][1],folder,flush=True)
    return packet
