"""K0.5 automatic native export, invoked only by the standalone Head service."""
import hashlib,json,os,subprocess,time,zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def package(home,run):
    return home/'exports'/run/'K05-Palette.zip'

def deliver(home,task,result,run):
    local=home/'k05-local.json'
    settings=json.loads(local.read_bytes()) if local.is_file() else {}
    game=settings.get('game') or os.getenv('K05_GAME')
    blender=settings.get('blender') or os.getenv('BLENDER_EXE')
    if not game or not blender:
        raise ValueError('模型已保存，请先运行 K05-Setup.cmd 选择 KK 和 Blender。')
    shaders=home/'resources/k05'
    cfg=dict(python=str(home/'k05-python/Scripts/python.exe'),blender=blender,game=game,shaders=str(shaders))
    for path in (cfg['python'],blender,HERE/'tools/kk_head_art.py',Path(game)/'Koikatu.exe',
                 shaders/'opaque_shader.bundle',shaders/'fixed_iris_gaze.bundle'):
        if not Path(path).is_file():raise ValueError('K0.5 缺少 '+str(path))
    model=Path(result['model'])
    target=package(home,run)
    work=target.parent
    work.mkdir(parents=True,exist_ok=False)
    config=work/'settings.json'
    config.write_text(json.dumps(cfg),'utf8')
    key='h'+hashlib.sha256((result['sha256']+run).encode()).hexdigest()[:12]
    log=work/'delivery.log'
    def invoke(script,*args):
        env=dict(os.environ)
        for var in ('PYTHONPATH','PYTHONHOME','PYTHONOPTIMIZE'):env.pop(var,None)
        with log.open('ab') as stream:
            proc=subprocess.Popen([cfg['python'],'-B','-X','utf8',HERE/script,*args],cwd=work,
                stdout=stream,stderr=subprocess.STDOUT,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            while proc.poll() is None:
                if (work/'palette/trial/status.txt').is_file():
                    task.update(label='KK 正在校准主辅肤色、拍摄并回读人物卡')
                time.sleep(1)
            if proc.returncode:raise ValueError('头模已保留，K0.5 导出失败。请关闭 KK 和工作室并核对 '+str(log))
    task.update(label='K0.5 正在烘焙眼睑、睫毛和原生形态键')
    invoke('native.py',model,work/'native',key,config)
    if task['cancel']:return
    job=json.loads((work/'native'/(key+'.json')).read_bytes())
    if job['sha256']!=result['sha256']:raise ValueError('本次头模指纹已变化')
    jobs=work/'jobs.json'
    jobs.write_text(json.dumps({key:job}),'utf8')
    task.update(label='正在制作 ZIPMOD，随后自动启动 KK 校色')
    invoke('export.py',jobs,cfg['game'],work/'palette')
    if task['cancel']:return
    artifact=work/'palette/K05-Palette.zip'
    with zipfile.ZipFile(artifact) as z:
        if z.testzip() or set(z.namelist())!={'mods/kf05_palette_'+key+'.zipmod','UserData/chara/female/K05_'+key+'.png','measurements/'+key+'.json'}:
            raise ValueError('卡包内容校验失败')
    artifact.replace(target)
    (work/'verified.json').write_text(json.dumps(dict(model=result['sha256'],sha=hashlib.sha256(target.read_bytes()).hexdigest())),'utf8')
