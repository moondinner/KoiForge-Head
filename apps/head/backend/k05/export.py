"""Local K0.5 post-bake exporter. One fresh output per run."""
from pathlib import Path
import sys, subprocess, hashlib, json, datetime, time, shutil
import tkinter as tk
from tkinter import filedialog
import UnityPy, numpy, PIL

here=Path(__file__).resolve().parent
def pick(title,suffix):
    path=filedialog.askopenfilename(title=title,filetypes=[(title,'*.'+suffix)])
    if not path:raise SystemExit(1)
    return Path(path)
def ps(script,*args):
    return ['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',here/script,*args]

if len(sys.argv)==4:
    jobs=json.loads(Path(sys.argv[1]).read_bytes())
    game=Path(sys.argv[2])
    out=Path(sys.argv[3]).resolve()
else:
    root=tk.Tk()
    root.withdraw()
    source=pick('选择 K0.5 原生烘焙包（五材质面部）','zipmod')
    ref=pick('选择原始正面头像','png')
    mask=pick('选择与头像对齐的分区 mask.png','png')
    exe=pick('选择 Koikatu.exe，开始游戏实测','exe')
    root.destroy()
    if exe.name.lower()!='koikatu.exe':raise ValueError('请选择 Koikatu.exe')
    game=exe.parent
    key='head_'+hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    jobs={key:dict(source=str(source),mask=str(mask),ref=str(ref))}
    out=source.parent/('K05-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
import re
if not jobs or not all(re.fullmatch('[a-z0-9_]{1,32}',k) for k in jobs):raise ValueError('任务编号无效')
if len(jobs)>8:raise ValueError('单次最多同时校准 8 个头模')
if not __debug__:raise RuntimeError('请关闭 Python 优化模式，保留模型回读校验')
if not (game/'Koikatu.exe').is_file():raise FileNotFoundError(game)
out.mkdir(parents=True,exist_ok=False)
(out/'delivery').mkdir()
(out/'jobs.json').write_text(json.dumps(jobs,ensure_ascii=False),'utf8')
for key in jobs:
    subprocess.run([sys.executable,'-B',here/'build.py',out,key],check=True)
subprocess.run(ps('compile.ps1','-Game',game,'-OutDir',out),check=True)
with subprocess.Popen(ps('run.ps1','-Game',game,'-Trial',out)) as session:
    for i in range(600):
        if session.poll() is not None:raise RuntimeError('KK 启动失败')
        if (out/'trial/status.txt').exists():break
        time.sleep(1)
    else:raise TimeoutError('KK 未加载校准插件')
    subprocess.run([sys.executable,'-B',here/'calibrate.py',out],check=True)
    if session.wait(timeout=120):raise RuntimeError('请检查测试环境清理日志')
subprocess.run([sys.executable,'-B',here/'package.py',out],check=True)
if len(sys.argv)==1:subprocess.Popen(['explorer.exe',out])
