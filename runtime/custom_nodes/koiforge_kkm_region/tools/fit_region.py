"""Freeze the K0.1 face solve before fitting the three ear tracks to the original labels."""
import os,sys,json,copy,argparse,hashlib
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
from scipy.optimize import least_squares

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def solve(native,directory,records,seam,pairs,source,target,cap,legacy,check,*,
          front,regions,ear_regions,strength,guard):
    import fit_kk_neutral as fit
    import kk_native_slider_fit as ns
    import control
    if target['ears'].any() or any(k=='ears' for k,*_ in pairs):
        raise ValueError('第一轮要求去耳分区')
    labelled,_,orig=fit.register(front,ear_regions,source)
    _,_,removed=fit.register(front,regions,source)
    if orig!=removed:raise ValueError('两张分区的配准不一致')
    semantic=fit.kk.read(fit.ROOT/'cache/kk_neutral_template_v01/landmarks.json')
    ear_pairs=[p for p in fit.landmarks(source,labelled,semantic) if p[0]=='ears']
    if len(ear_pairs)!=6:raise ValueError('第二轮需要左右耳各三个参考点')
    first=copy.deepcopy(records)
    _,_,stage1,face_report=control.solve(native,directory,first,seam,pairs,source,target,cap,legacy,check,
                                       strength=strength,guard=guard)
    values=stage1['slider_values']
    slider=ns.StockSliders(directory,records,True)
    free=[k for k in slider.ids if k not in values]
    if free!=[47,50,51] or len(values)!=29 or set(values)-set(slider.ids):
        raise RuntimeError('原生滑杆版本或耳部分组发生变化')
    slots=[slider.ids.index(k) for k in free]
    locked=np.array([values.get(k,r) for k,r in zip(slider.ids,slider.default)])
    def merge(ears):
        x=locked.copy()
        x[slots]=ears
        return x
    # Compute KKM's ear interpolation on its original template. Include only the
    # ear residuals and the stock per-slider regularizer in this second solve.
    name='cf_O_face'
    raw=records[name]['pos']
    uv=fit.kk.project(raw)
    a,b=np.moveaxis(np.asarray([p[1:] for p in ear_pairs]),1,0)
    distance,ids=cKDTree(uv).query(a,k=3)
    mouth=[p[1] for p in pairs if p[0]=='mouth'][1][1]
    lower=fit.visible_span(source['skin'],1)[1]
    chin=fit.smoothstep((uv[:,1]-mouth-.18*(lower-mouth))/(.32*(lower-mouth)))
    valid=(distance[:,0]<35)&(chin[ids[:,0]]<.85)
    if not valid.any():raise ValueError('没有有效原生耳部锚点')
    a,b,ids,distance=a[valid],b[valid],ids[valid],distance[valid]
    interp=1/np.maximum(distance,1.)
    interp/=interp.sum(axis=1,keepdims=True)
    def anchors(x):
        return fit.kk.project(slider.deform(slider.evaluate(x),name,ids.ravel())[0])
    rest=anchors(slider.default)
    def error(x):
        return a+np.einsum('ij,ijk->ik',interp,(anchors(x)-rest).reshape(len(ids),3,2))-b
    def rms(x):return float(np.mean(np.linalg.norm(error(x),axis=1)))
    def objective(z):
        return np.r_[.8*error(merge(z)).ravel(),8*(z-locked[slots])]
    result=least_squares(objective,locked[slots],bounds=(0,1),max_nfev=65,diff_step=.001)
    if not result.success or not np.isfinite(result.x).all():raise RuntimeError('耳部拟合没有收敛')
    # Let the original worker apply and validate all bones and expression matrices.
    # The hook is private to this subprocess. Verify agreement against its native
    # residual, including that the frozen 29 tracks survive geometry acceptance.
    result.x=merge(result.x)
    def frozen(residual,x0,**opts):
        for x in (locked,result.x):
            if not np.isclose(residual(x,False)['ears'],rms(x),atol=1e-7,rtol=0):
                raise ValueError('原生耳部标点计算不一致')
        return result
    prev=ns.least_squares
    try:
        ns.least_squares=frozen
        crown,linear,report=native(directory,records,seam,pairs+ear_pairs,source,
                                   {**target,'ears':labelled['ears']},cap,legacy,check)
    finally:
        ns.least_squares=prev
    delta=max(abs(report['slider_values'][k]-v) for k,v in values.items())
    if delta>1e-12 or report['native_strength']!=1.:
        raise ValueError('原生几何检查改变了已锁定的脸部参数')
    tris=control.main_faces(first[name])
    before,after=first[name]['pos'],records[name]['pos']
    main=np.unique(tris)
    outline_before=control.projected(before,tris)
    outline_after=control.projected(after,tris)
    samples={k:slice(lo,hi+1) for k,(lo,hi) in face_report['ranges'].items()}
    shifts={k:float(np.abs(outline_before[ys]-outline_after[ys]).max()) for k,ys in samples.items()}
    dist=np.linalg.norm(fit.kk.project(after)-fit.kk.project(before),axis=1)
    drift=float(dist[main].max())
    if not np.isfinite(list(shifts.values())).all() or max(shifts.values())>1.:
        raise ValueError('耳部滑杆牵动脸部轮廓超过 1 个配准像素，停止交付')
    info=dict(schema='kkm-dual-v1',strength=strength,guard=guard,
        masks=dict(geometry=sha(regions),ear=sha(ear_regions)),registration_exact=True,
        face=face_report,locked=values,ear_ids=free,ear_anchors=ear_pairs,valid=valid.tolist(),
        ear_before={k:float(locked[j]) for k,j in zip(free,slots)},
        ear_after={k:report['slider_values'][k] for k in free},ear_error_before_px=rms(locked),
        ear_error_after_px=rms(result.x),locked_max_delta=delta,edge_max_shift_px=shifts,
        main_face_max_shift_px=drift,all_max_shift_px=float(dist.max()),changed_vertex_count=int((dist>1e-6).sum()))
    return crown,linear,report,info,{name:r['pos'] for name,r in first.items()}

def main():
    flags=argparse.ArgumentParser(add_help=False)
    flags.add_argument('--strength',type=float,required=True)
    flags.add_argument('--guard',type=float,required=True)
    flags.add_argument('--ear-regions',type=Path,required=True)
    opt,rest=flags.parse_known_args()
    front=Path(rest[rest.index('--front')+1])
    regions=Path(rest[rest.index('--regions')+1])
    sys.argv[1:]=rest
    sys.path[:0]=[os.environ['KF_CORE_TOOLS'],os.environ['KF_WIDTH_DIR']]
    import fit_kk_neutral as fit
    import kk_native_slider_fit as ns
    native=ns.fit_native_sliders
    def adjusted(path,*args):
        crown,linear,report,info,snapshot=solve(native,path,*args,front=front,regions=regions,
            ear_regions=opt.ear_regions,strength=opt.strength,guard=opt.guard)
        out=Path(path).parent
        (out/'dual_report.json').write_text(json.dumps(info,ensure_ascii=False,allow_nan=False,indent=2),'utf8')
        np.savez_compressed(out/'face_stage.npz',**snapshot)
        return crown,linear,report
    ns.fit_native_sliders=adjusted
    try:fit.main()
    finally:ns.fit_native_sliders=native

if __name__=='__main__':main()
