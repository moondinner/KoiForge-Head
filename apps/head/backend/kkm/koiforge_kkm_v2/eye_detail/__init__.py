"""Local Blender finishing step, run inside an unpublished KKM lids stage."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SCRIPTS = ('isolate', 'measure', 'apply_detail', 'verify', 'scan')


def version():
    files = [Path(__file__), *(HERE / (name + '.py') for name in SCRIPTS)]
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def finish(task, lids):
    model = lids / 'head_lower_eyelids.blend'
    fit = task.fit
    config = dict(model=str(model), fit=str(fit / 'fit_report.json'),
                  ref=str(fit / 'registered_front.png'))
    # Work on disposable outputs until both the geometry and reloaded drivers pass.
    with tempfile.TemporaryDirectory(dir=task.work, prefix='eye-') as tmp:
        work = Path(tmp)
        (work / 'input.json').write_text(json.dumps(config), encoding='utf8')
        for name in SCRIPTS:
            script = str(HERE / (name + '.py'))
            if name == 'measure':
                cmd = [task.py, '-B', '-X', 'utf8', script, str(work)]
            else:
                cmd = [task.env['BLENDER_EXE'], '-b', '--factory-startup', '--disable-autoexec',
                       '-t', '8', '--python-exit-code', '1', '-P', script, '--', str(work)]
            log = task.work / ('eye-' + name + '.log')
            with log.open('wb') as stream:
                result = subprocess.run(cmd, cwd=work, env=task.env, stdout=stream,
                                        stderr=subprocess.STDOUT, timeout=600,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode:
                raise RuntimeError(f'眼周适配失败，请检查 {log}')
        def read(name):
            return json.loads((work / (name + '.json')).read_bytes())
        qa, scan = read('checks'), read('sweep')
        if len(scan) != 26 or len(qa['hits']) != 9 or min(v['samples'] for v in scan.values()) <= 0:
            raise ValueError('眼周验证采样不完整')
        stats = dict(samples=sum(v['samples'] for v in scan.values()),
                     occluded=sum(v['occluded'] for v in scan.values()),
                     closed=sum(sum(v.values()) for v in qa['hits'].values()))
        report = dict(schema='eye-detail/1', stats=stats, fit=read('fit'),
                      geometry=qa, sweep=scan, audit=read('audit'))
        for src, dst in [('eyes.png','open.png'), ('half.png','half.png'),
                         ('closed.png','closed.png'), ('fulleyes.png','eye_front.png'),
                         ('fullhalf.png','eye_half.png'), ('fullclosed.png','eye_closed.png'),
                         ('angle.png','eye_angle.png')]:
            shutil.copyfile(work / src, lids / dst)
        (lids / 'eye_detail.json').write_text(json.dumps(report, allow_nan=False, indent=2), encoding='utf8')
        os.replace(work / 'head.blend', model)
        task.record['eyeDetail'] = stats
