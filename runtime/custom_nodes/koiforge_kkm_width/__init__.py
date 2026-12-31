"""Optional head contour fitting for KKM 2."""
from pathlib import Path
import json,uuid,os

HERE=Path(__file__).resolve().parent
from .. import koiforge_kkm_v2 as n
V2 = HERE.parent / "koiforge_kkm_v2"
s=n.s
MODES=['脸颊约束','仅排除耳缘','原生基准']

def run_fit(parent,strength,guard):
    s.verify(parent)
    src=parent['src']
    recipe=dict(stage='fit_width',interface=s.digest(V2/'stages.py'),engine=s.core.check_engine(),
                parent=parent['id'],role=src['role'],strength=float(strength),guard=float(guard),
                files={f:s.digest(HERE/f) for f in ('__init__.py','tools/fit_width.py','control.py')})
    base=s.root()/'fit_width'
    code=s.ident(recipe)
    index=base/(code+'.json')
    hit=index.exists() and not src.get('force')
    folder=base/(s.read(index)['folder'] if hit else uuid.uuid4().hex[:16])
    packet=dict(src=src,id=code,work=folder,stage='fit',
                trace=parent['trace']+[('fit_width','复用' if hit else '执行')])
    if hit:
        s.verify(packet)
        return packet
    t=s.core.Task(folder)
    t.fork(parent['work'])
    t.engine=HERE
    t.env['KF_CORE_TOOLS']=str(s.core.ENGINE/'tools')
    t.call('fit_width','--front',t.asset('bald'),'--regions',t.work/'preflight/regions_prepared.png',
           '--out',t.fit,'--fit-method','native-sliders','--strength',strength,'--guard',guard)
    if s.read(t.fit/'fit_report.json')['fit_method']!='native-sliders':raise ValueError('原生拟合未生效')
    files=['head_open_KK.blend','head.blend','neutral_positions.npz','slider_parameters.json',
           'fit_report.json','slider_key_transforms.npz','width_report.json']
    t.record['geometry']={f:s.digest(t.fit/f) for f in files}
    s.dump(t.work/'run.json',t.record)
    listing={f.relative_to(folder).as_posix():s.digest(f) for f in sorted(folder.rglob('*'))
             if f.is_file() and f!=folder/'stage.json' and f.suffix not in ('.log','.pyc')}
    s.dump(folder/'stage.json',dict(id=code,recipe=recipe,files=listing))
    tmp=base/(folder.name+'.tmp')
    s.dump(tmp,dict(folder=folder.name))
    os.replace(tmp,index)
    return packet

def summary(report):
    pick=report['selected']
    label={'clean':'仅排除耳缘','constrained':'已启用约束','within_tolerance':'已达容差，保留原生',
           'safety_fallback':'未改善或下颌变化过大，保留原生','invalid_sections':'截面异常，保留原生'}[pick]
    states=report['states']
    src=states['original']
    dst=states.get(pick,src)
    def pair(i):return f'{src[i]:+.1f}% → {dst[i]:+.1f}%'
    return (f"{label} · 耳缘修正 {len(report['edits']) if pick in ('clean','constrained') else 0} 点\n"
            f"相对分色图 · 头高对齐\n脸颊 {pair(1)}   嘴部 {pair(2)}\n下颌 {pair(3)}")

class WidthFit(n.Fit):
    def run(self,ready,contour,strength,jaw_guard):
        if contour==MODES[2]:
            out=super().run(ready)
            out.values+=('原生基准 · 未附加脸宽约束','')
            return out
        if contour not in MODES or not (.1<=strength<=3 and 0<=jaw_guard<=24):
            raise ValueError('脸宽选项无效')
        p=run_fit(ready,strength if contour==MODES[0] else 0.,jaw_guard if contour==MODES[0] else 0.)
        f=p['work']/'result'
        board=n.sheet([f/('open_'+v+'.png') for v in ('front','oblique','profile')],3)
        params=f/'slider_parameters.json'
        report=f/'width_report.json'
        return n.show(board,p,board,n.image(f/'guides_overlay.jpg'),json.dumps(s.read(params)['slider_values']),
                      str(params),str(n.blend(p)),summary(s.read(report)),str(report))
