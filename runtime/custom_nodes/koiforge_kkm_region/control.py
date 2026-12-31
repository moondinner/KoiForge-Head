"""Adjust native contour targets using only the subject's registered labels and stock bone tracks."""
import copy
import cv2
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
import fit_kk_neutral as fit
from fit_kk_neutral import kk
from kk_native_slider_fit import StockSliders

def main_faces(record):
    f=record['faces']
    e=np.vstack((f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]))
    _,labels=connected_components(coo_matrix((np.ones(len(e)),(e[:,0],e[:,1])),
                          shape=(len(record['pos']),)*2),directed=False)
    return f[np.all(labels[f]==np.argmax(np.bincount(labels)),axis=1)]

def projected(xyz,faces):
    mask=np.zeros((kk.N,kk.N),np.uint8)
    pts=np.rint(kk.project(xyz)).astype('int32')
    for tri in faces:cv2.fillConvexPoly(mask,pts[tri],1)
    rows=mask.any(axis=1)
    ext=np.column_stack((mask.argmax(1),kk.N-1-mask[:,::-1].argmax(1))).astype(float)
    ext[~rows]=np.nan
    return ext

def reference(target):
    skin=target['skin']; ears=target['ears']
    eye_y=float(fit.center(target['eyes'])[1])
    mouth_y=float(fit.mouth_points(target['mouth'])[1,1])
    chin_y=float(fit.visible_span(skin,1)[1])
    center=float(fit.center(target['eyes'])[0])
    if not eye_y<mouth_y<chin_y:raise ValueError('无法识别眼睛、嘴、下巴的高度顺序')
    height=mouth_y-eye_y
    ranges={'eyes':(eye_y+.02*height,eye_y+.14*height),
            'cheek':(eye_y+.39*height,eye_y+.77*height),
            'mouth':(mouth_y-.055*height,mouth_y+.055*height),
            'jaw':(mouth_y+.28*(chin_y-mouth_y),mouth_y+.61*(chin_y-mouth_y))}
    bands={k:np.arange(round(lo),round(hi)+1) for k,(lo,hi) in ranges.items()}
    ext=np.full((len(skin),2),np.nan)
    for y in np.flatnonzero(skin.any(axis=1)):
        row=skin[y].copy()
        xs=np.flatnonzero(row)
        if eye_y-.40*height<=y<mouth_y and ears[y].any():
            for sign in (-1,1):
                ear=np.flatnonzero(ears[y])
                half=ear[sign*(ear-center)>0]
                if len(half)<max(3,height*.025):continue
                gate=half.max() if sign<0 else half.min()
                if abs(gate-center)<.18*(xs[-1]-xs[0]):continue
                if sign<0:row[:gate+1]=False
                else:row[gate:]=False
            new=np.flatnonzero(row)
            if len(new) and np.ptp(new)>.58*np.ptp(xs) and new[0]<center<new[-1]:xs=new
        ext[y]=xs[[0,-1]]
    return ext,bands,center

def clean_targets(pairs,ext,center):
    cleaned=copy.deepcopy(pairs);edits=[]
    for k,a,b in cleaned:
        if k!='face':continue
        y=round(b[1]);x=ext[y,int(b[0]>center)]
        if np.isfinite(x) and abs(x-b[0])>1:
            edits.append([y,int(b[0]),int(x)])
            b[0]=float(x)
    return cleaned,edits

def solve(original,directory,records,seam,pairs,source,target,cap,legacy_field,check_geometry,*,strength,guard):
    base=copy.deepcopy(records)
    face=base['cf_O_face']
    tris=main_faces(face)
    ref,ranges,center=reference(target)
    cleaned,edits=clean_targets(pairs,ref,center)
    def widths(spans):
        return np.array([np.mean(np.diff(spans[ys],axis=1)) for ys in ranges.values()])
    want=widths(ref)
    if not np.all(np.isfinite(want)&(want>0)):raise ValueError("脸部采样区缺失，请检查分色或改用原生基准")
    def state(pos):
        return np.round(100*(widths(projected(pos,tris))/want-1),3).tolist()
    states={}
    def attempt(newpairs,label):
        rec=copy.deepcopy(base)
        data=original(directory,rec,seam,newpairs,source,target,cap,legacy_field,check_geometry)
        p=rec['cf_O_face']['pos']
        states[label]=state(p)
        return rec,data
    a,old=attempt(pairs,'original')
    if edits:b,trial=attempt(cleaned,'clean')
    else:
        b,trial=a,old
        states['clean']=states['original']
    original_width=widths(projected(a['cf_O_face']['pos'],tris))
    old_x=np.array([old[2]['slider_values'][i] for i in sorted(old[2]['slider_values'])])
    wrap=dict(edits=edits,states=states,ref=want.tolist(),ranges={k:[int(v[0]),int(v[-1])] for k,v in ranges.items()})
    def select(rec,data,why):
        for k,r in rec.items():records[k]['pos']=r['pos']
        wrap['selected']=why
        return (*data,wrap)
    if strength==0:return select(b,trial,'clean')
    if not edits and guard==0 and abs(original_width[1]/want[1]-1)<.015:return select(a,old,'within_tolerance')
    # Physical section widths of the skinned mesh. Use only the main connected
    # component and intersect its edges with horizontal scan lines. Never scale X.
    from scipy.spatial import cKDTree
    from scipy.optimize import least_squares
    import kk_native_slider_fit as ns
    slider=StockSliders(directory,base,bool(target['ears'].any()))
    pos=face['pos']
    uv=kk.project(pos)
    edges=np.unique(np.sort(np.vstack((tris[:,[0,1]],tris[:,[1,2]],tris[:,[2,0]])),axis=1),axis=0)
    samples=[];weights=[];desired=[]
    oldpos=a['cf_O_face']['pos']
    for band,wgt,count in [('eyes',.38*strength,3),('cheek',strength,9),('mouth',.70*strength,3),('jaw',guard,5)]:
        ys=ranges[band]
        for y in np.linspace(ys[0],ys[-1],count):
            i=round(y)
            samples.append(y)
            weights.append(wgt)
            desired.append(np.median(np.diff(ref[i-3:i+4],axis=1)))
    yy=np.array(samples)
    weights=np.array(weights)
    desired=np.array(desired)
    # Narrow the differentiable probe to lateral vertices with a generous margin.
    e_uv=uv[edges]
    keep=(np.min(e_uv[:,:,1],axis=1)<yy.max()+100)&(np.max(e_uv[:,:,1],axis=1)>yy.min()-100)
    keep&=np.max(abs(e_uv[:,:,0]-kk.ORIGIN[0]),axis=1)>48
    verts,index=np.unique(edges[keep].ravel(),return_inverse=True)
    index=index.reshape(-1,2)
    def section(pts):
        coords=kk.project(pts)
        x1,y1=coords[index[:,0]].T
        x2,y2=coords[index[:,1]].T
        dy=y2-y1
        dy[abs(dy)<1e-8]=1e-8
        u=(yy[:,None]-y1)/dy
        valid=(u>=0)&(u<=1)
        x=x1+u*(x2-x1)
        left=np.min(x,axis=1,where=valid,initial=kk.N)
        right=np.max(x,axis=1,where=valid,initial=0)
        return right-left, np.column_stack([left[-5:],right[-5:]])
    baseline,old_edges=section(oldpos[verts])
    # Registered ear-free label edges, matching the same five heights as K0.2.
    target_edges=np.array([np.median(ref[round(y)-3:round(y)+4],axis=0) for y in yy[-5:]])
    desired[-5:]=np.diff(target_edges,axis=1).ravel()
    lower=fit.visible_span(source['skin'],1)[1]
    my=[a1 for k,a1,_ in pairs if k=='mouth'][1][1]
    chin=fit.smoothstep((uv[verts,1]-my-.18*(lower-my))/(.32*(lower-my)))[:,None]
    dist=cKDTree(seam).query(pos[verts])[0]
    seam_mix=fit.smoothstep((dist-.001)/.012)[:,None]
    chin_orig=legacy_field(pos)[verts]
    # Keep the projected eye centres from the validated native solve.
    eyes=['cf_Ohitomi_L02','cf_Ohitomi_R02']
    picks={k:np.arange(0,len(base[k]['pos']),max(1,len(base[k]['pos'])//16)) for k in eyes}
    eye0=np.vstack([kk.project(a[k]['pos'][picks[k]]).mean(0) for k in eyes])
    def evaluate(params):
        bones=slider.evaluate(params)
        coords=slider.deform(bones,'cf_O_face',verts)[0]
        pp=pos[verts]+(coords-pos[verts])*seam_mix
        pp=pp+(chin_orig-pp)*chin
        pp[dist<1e-7]=pos[verts][dist<1e-7]
        return *section(pp), np.vstack([kk.project(slider.deform(bones,k,picks[k])[0]).mean(0) for k in eyes])
    if (not np.isfinite(desired).all() or np.min(baseline)<=0 or
            not np.allclose(evaluate(old_x)[0],baseline,rtol=0,atol=1e-4)):
        return select(a,old,'invalid_sections')
    start=np.array([trial[2]['slider_values'][j] for j in slider.ids])
    def augment(residual,x0,**options):
        def objective(params):
            widths,jaw,centers=evaluate(params)
            # Width and twice-centre residuals give equal weight to both contour sides.
            axis=guard*(jaw-target_edges).sum(1)
            return np.r_[residual(params),weights*(widths-desired),axis,4.*(centers-eye0).ravel()]
        return least_squares(objective,start,**options)
    # Only the isolated fitting worker sees this extra term. KKM still owns bounds,
    # geometry acceptance, seam protection, chin, skinning and all expression transforms.
    prev=ns.least_squares
    try:
        ns.least_squares=augment
        candidate,res=attempt(cleaned,'constrained')
    finally:
        ns.least_squares=prev
    final,chosen_edges=section(candidate['cf_O_face']['pos'][verts])
    def mae(edges):return float(np.mean(np.abs(edges-target_edges)))
    wrap['jaw_reference']=dict(source='registered_earless_skin',sample_y=yy[-5:].tolist(),
        target_lr=target_edges.tolist(),before_lr=old_edges.tolist(),after_lr=chosen_edges.tolist(),
        mae_before_px=mae(old_edges),mae_after_px=mae(chosen_edges))
    wrap.update(measured=list(map(float,final)),baseline=baseline.tolist(),targets=desired.tolist(),
                sample_y=yy.tolist(),jaw_delta_max=float(np.max(abs(final[-5:]-baseline[-5:]))))
    wrap['eye_delta']=(np.vstack([kk.project(candidate[k]['pos'][picks[k]]).mean(0) for k in eyes])-eye0).tolist()
    if (not np.isfinite(states['constrained']).all() or np.min(final)<=0 or
            abs(states['constrained'][1])>=abs(states['original'][1]) or
            (guard>0 and mae(chosen_edges)>mae(old_edges)+.5)):
        return select(a,old,'safety_fallback')
    return select(candidate,res,'constrained')
