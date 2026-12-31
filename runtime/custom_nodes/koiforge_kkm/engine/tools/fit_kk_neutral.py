"""Build a fixed-topology KK neutral head from an aligned front image and label map."""
from kkm_paths import configured
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import distance_transform_edt, gaussian_filter1d, map_coordinates
from scipy.spatial import ConvexHull, cKDTree
from scipy.spatial.distance import cdist

from kk_front_guides import register, save_guides, visible_span
from kk_neutral_template import ROOT, BLENDER_SCRIPT, center, components, digest, kk, template, write


def band(mask):
    x0,x1=visible_span(mask,0)
    x=np.arange(x0,x1+1)
    values=mask[:,x]
    good=values.any(axis=0)
    lo=np.argmax(values,axis=0)
    hi=len(mask)-1-np.argmax(values[::-1],axis=0)
    return x[good],lo[good],hi[good]


def section(mask, axis_value):
    x=np.flatnonzero(mask[int(round(axis_value))])
    if not len(x):
        raise ValueError('轮廓采样行为空')
    return x[[0,-1]]


def mouth_points(mask):
    x,lo,hi=band(mask)
    col=np.asarray([x[0],round(x.mean()),x[-1]])
    mid=np.interp(col,x,(lo+hi)/2)
    return np.column_stack((col,mid))


def landmarks(source,target,semantic):
    pairs=[]
    def add(name,a,b):
        pairs.append((name,np.asarray(a,float).tolist(),np.asarray(b,float).tolist()))
    def levels(m,nose,mouth):
        top,chin=visible_span(m['skin'],1)
        eyes=center(m['eyes'])[1]
        return np.array([top,eyes,nose[1],mouth[1],chin])
    a=levels(source,semantic['nose'],semantic['mouth'][1])
    nose=center(target['nose'])
    mouth=mouth_points(target['mouth'])
    b=levels(target,nose,mouth[1])
    for index,ratios in enumerate(([.06,.13,.25,.40,.58,.77,.94],
                                   [.12,.40,.70,.95],[.15,.50,.85],[.10,.35,.60,.83,.95])):
        for ratio in ratios:
            y=a[index]+ratio*(a[index+1]-a[index])
            ty=b[index]+ratio*(b[index+1]-b[index])
            for x,tx in zip(section(source['skin'],y),section(target['skin'],ty)):
                add('face',[x,y],[tx,ty])
    for group in ['eyes','brows']:
        for orig,dest in zip(components(source[group],2,group),components(target[group],2,group)):
            def samples(mask):
                x,lo,hi=band(mask)
                coords=[]
                for q in [.02,.15,.33,.50,.68,.85,.98]:
                    col=x[0]+q*(x[-1]-x[0])
                    bottom,top=np.interp(col,x,hi),np.interp(col,x,lo)
                    depths=[top,bottom] if group=='eyes' else [(top+bottom)/2]
                    coords.extend((col,z) for z in depths)
                return coords
            for p,q in zip(samples(orig),samples(dest)):
                add(group,p,q)
    if target['ears'].any():
        for i,(orig,dest) in enumerate(zip(components(source['ears'],2,'ears'),components(target['ears'],2,'ears'))):
            for ratio in [.12,.48,.82]:
                def ear(mask):
                    lo,hi=visible_span(mask,1)
                    y=lo+ratio*(hi-lo)
                    return [section(mask,y)[i],y]
                add('ears',ear(orig),ear(dest))
    for k in [0,-1]:
        def pole(mask):
            y=visible_span(mask,1)[k]
            return [np.mean(section(mask,y)),y]
        add('crown' if k==0 else 'chin',pole(source['skin']),pole(target['skin']))
    add('nose',semantic['nose'],nose)
    for p,q in zip(semantic['mouth'],mouth):
        add('mouth',p,q)
    return pairs


def smoothstep(t):
    t=np.clip(t,0.,1.)
    return t*t*(3-2*t)


def shell_field(source, target):
    top,chin=visible_span(source,1)
    target_top,target_chin=visible_span(target,1)
    levels=np.linspace(.025,.975,65)
    rows=top+levels*(chin-top)
    src=np.stack([section(source,y) for y in rows])
    dst=np.stack([section(target,target_top+t*(target_chin-target_top)) for t in levels])
    width=np.ptp(visible_span(target,0))/np.ptp(visible_span(source,0))
    ratios=gaussian_filter1d(np.ptp(dst,axis=1)/np.ptp(src,axis=1),2)
    centers=gaussian_filter1d(dst.mean(1)-src.mean(1),2)
    origin=kk.ORIGIN[0]
    def shift(points):
        x,y=kk.project(points).T
        # The back of the head inherits only the overall width of the cranium.
        side=1-smoothstep((points[:,1]-.005)/.05)
        local_scale=np.interp(y,rows,ratios)
        dx=(x-origin)*(width-1)+side*((x-origin)*(local_scale-width)+np.interp(y,rows,centers))
        return np.column_stack((dx,np.zeros_like(dx)))
    return shift


def compact_field(anchors, shifts, radius):
    def kernel(points):
        r=cdist(points,anchors)/radius
        return np.maximum(0,1-r)**4*(4*r+1)
    weights=np.linalg.solve(kernel(anchors)+.012*np.eye(len(anchors)),shifts)
    return lambda points:kernel(points)@weights


def round_cranium(points, target, native_shell):
    # A common curved surface for the native forehead and the detachable crown.
    # Use the reference for frontal sections and the KK shell for sagittal depth.
    top,chin=visible_span(target,1)
    height=(chin-top)/kk.SCALE
    peak=native_shell[native_shell[:,2].argmax()]
    equator=peak[2]-.44*height
    weight=smoothstep((points[:,2]-equator)/(.18*height))
    keep=weight>0
    if not keep.any():
        return points
    rows=np.arange(top,round(top+.58*(chin-top)))
    edges=np.stack([section(target,y) for y in rows])
    radius=gaussian_filter1d(np.ptp(edges,axis=1)*.5,3)/kk.SCALE
    center_x=gaussian_filter1d(edges.mean(1)-kk.ORIGIN[0],3)/kk.SCALE
    upper=native_shell[native_shell[:,2]>=equator]
    depth=np.ptp(upper[:,1])*.5
    origin=np.array([np.median(center_x),peak[1],equator])
    radii=np.array([radius.max(),depth,peak[2]-equator])
    u=(points[keep]-origin)/radii
    u/=np.linalg.norm(u,axis=1)[:,None]
    rounded=origin+u*radii
    y=kk.project(rounded)[:,1]
    # Estimate the section aspect away from the apex. A one-pixel contour at the
    # pole is too noisy to define its azimuth and can fold neighbouring triangles.
    stable=rows>top+.03*(chin-top)
    row_z=kk.Z0+(kk.ORIGIN[1]-rows[stable])/kk.SCALE
    ellipse_radius=radii[0]*np.sqrt(1-np.clip((row_z-equator)/radii[2],0,1)**2)
    ratio=np.interp(y,rows[stable],radius[stable]/ellipse_radius)
    rounded[:,0]=np.interp(y,rows,center_x)+radii[0]*u[:,0]*ratio
    points[keep]+=(rounded-points[keep])*weight[keep,None]
    return points


def legacy_fit_field(pairs, seam, source, target):
    shell=shell_field(source['skin'],target['skin'])
    layers=[]
    for groups,radius in [(('eyes','nose','mouth'),180),(('ears',),86)]:
        selected=[(a,b) for tag,a,b in pairs if tag in groups]
        if not selected:
            continue
        a,b=np.moveaxis(np.asarray(selected),1,0)
        anchors=np.zeros((len(a),3))
        anchors[:,0]=(a[:,0]-kk.ORIGIN[0])/kk.SCALE
        anchors[:,2]=kk.Z0+(kk.ORIGIN[1]-a[:,1])/kk.SCALE
        ear_layer='ears' in groups
        anchors[:,1]=.005 if ear_layer else -.08
        layers.append((ear_layer,compact_field(a,b-a-shell(anchors),radius)))
    protected=cKDTree(seam)
    def move(points):
        shift=shell(points)
        uv=kk.project(points)
        for ear_layer,field in layers:
            if ear_layer:
                weight=1-smoothstep(np.abs(points[:,1]-.005)/.055)
            else:
                weight=smoothstep((-.009-points[:,1])/.040)
            shift+=field(uv)*weight[:,None]
        shift*=smoothstep((protected.query(points)[0]-.004)/.038)[:,None]
        out=points.astype(float).copy()
        out[:,0]+=shift[:,0]/kk.SCALE
        out[:,2]-=shift[:,1]/kk.SCALE
        return out
    return move


def fit_field(pairs, seam, source, target, cache=None):
    from kk_continuous_fit import make_field
    return make_field(pairs,seam,source,target,cache)


def fit_brows(record, visible, target, face_depth):
    points=record['pos']
    pixels=kk.project(points)
    for src,dst in zip(components(visible,2,'眉毛'),components(target,2,'眉毛')):
        x,lo,hi=band(src)
        tx,tlo,thi=band(dst)
        select=(pixels[:,0] < kk.ORIGIN[0]) if center(src)[0]<kk.ORIGIN[0] else (pixels[:,0]>=kk.ORIGIN[0])
        px,py=pixels[select].T
        def contour(sample,columns,lower,upper):
            sigma=max(1.,.015*np.ptp(columns))
            mid=gaussian_filter1d((lower+upper)/2,sigma)
            half_width=gaussian_filter1d((upper-lower+1)/2,sigma)
            return np.interp(sample,columns,mid),np.interp(sample,columns,half_width)
        new_x=tx[0]+(px-x[0])*np.ptp(tx)/np.ptp(x)
        old_mid,old_half_width=contour(px,x,lo,hi)
        new_mid,new_half_width=contour(new_x,tx,tlo,thi)
        # Keep a positive local scale for the support mesh, including at a
        # one-pixel tip. Its UVs and native shape-key topology stay intact.
        thickness=np.clip(new_half_width/old_half_width,.15,2.8)
        new_y=new_mid+(py-old_mid)*thickness
        points[select,0]+=(new_x-px)/kk.SCALE
        points[select,2]-=(new_y-py)/kk.SCALE
    # Lateral travel over the curved forehead changes the depth of the skin below the sheet.
    missing=~np.isfinite(face_depth)
    nearest=distance_transform_edt(missing,return_distances=False,return_indices=True)
    depth=face_depth[tuple(nearest)]
    xy=kk.project(points)
    points[:,1]=map_coordinates(depth,xy.T[::-1],order=1,mode='nearest')-.00055


def boundary(mask):
    return mask & ~cv2.erode(mask.astype('uint8'),np.ones((3,3),np.uint8)).astype(bool)


def measure(source,target,actual,photo,records,semantic,out):
    overlay=photo.copy()
    results={}
    for name in ('skin','eyes','brows'):
        wanted=boundary(target[name])
        reference_y=mouth_points(target['mouth'])[1,1]
        for label,mask in [('before',source[name]),('after',actual[name])]:
            edge=boundary(mask)
            if name=='skin':
                edge[:round(reference_y)]=False
                wanted[:round(reference_y)]=False
            da=cv2.distanceTransform((~wanted).astype('uint8'),cv2.DIST_L2,5)[edge]
            db=cv2.distanceTransform((~edge).astype('uint8'),cv2.DIST_L2,5)[wanted]
            results.setdefault(name,{})[label]=dict(mean_px=float((da.mean()+db.mean())/2),
                p95_px=float(max(np.percentile(da,95),np.percentile(db,95))))
            if label=='after':
                overlay[cv2.dilate(edge.astype('uint8'),np.ones((3,3),np.uint8)).astype(bool)]=(5,136,130)
    face=records['cf_O_face']['pos']
    observed=kk.project(face[[semantic['nose_index'],*semantic['mouth_indices']]])
    desired=np.vstack([center(target['nose']),mouth_points(target['mouth'])])
    results['nose_and_lip_landmark_distances_px']=np.linalg.norm(observed-desired,axis=1).tolist()
    for p in np.rint(observed).astype(int):
        cv2.circle(overlay,tuple(p),3,(5,136,130),-1)
    Image.fromarray(overlay).save(out/'fit_overlay.jpg',quality=94)
    from kk_continuous_fit import outer_face_metrics
    results['outer_face']=outer_face_metrics(records['cf_O_face'],target)
    return results


def panel(out,open_shell=False):
    views=('open_front.png','open_oblique.png','open_profile.png') if open_shell else ('front.png','three_quarter.png','profile.png')
    labels=[('native_front.png','KK 模板与推定颅顶'),('registered_front.png','配准参考'),(views[0],'正面'),
            ('fit_overlay.jpg','投影叠线'),(views[1],'斜侧'),(views[2],'侧面')]
    sheet=Image.new('RGB',(1200,870),'#f5f3ef')
    draw=ImageDraw.Draw(sheet)
    font=ImageFont.truetype('msyh.ttc',20)
    for i,(file,title) in enumerate(labels):
        x,y=i%3*400,i//3*435
        with Image.open(out/file) as im:
            sheet.paste(im.convert('RGB').resize((400,400),Image.Resampling.LANCZOS),(x,y))
        draw.text((x+12,y+402),title,fill='#302e32',font=font)
    sheet.save(out/'comparison.jpg',quality=92)


def mesh_checks(records, originals, allowed_depth=()):
    checks={}
    for name,rec in records.items():
        original=originals[name]
        points=rec['pos']
        faces=rec['faces']
        def area_vectors(vertices):
            p=vertices[faces]
            return np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0])
        a,b=area_vectors(original),area_vectors(points)
        area=np.linalg.norm(a,axis=1)
        valid=area>2e-12
        ratios=np.linalg.norm(b[valid],axis=1)/area[valid]
        reversed_normals=int(np.count_nonzero(np.sum(a[valid]*b[valid],axis=1)<0))
        if not np.isfinite(points).all() or min(ratios)<1e-5 or (name not in ('cf_O_face','cf_O_mayuge',*allowed_depth) and not np.array_equal(points[:,1],original[:,1])):
            raise ValueError(f'{name} 拟合坐标、深度或三角面检查失败')
        checks[name]=dict(minimum_area_ratio=float(min(ratios)),normals_turned_over_90deg=reversed_normals)
    return checks


def check_skull(face, crown, native_face, native_crown, polygons):
    tri=np.array([[f[0],f[i],f[i+1]] for f in polygons for i in range(1,len(f)-1)])
    def area_vectors(v):
        p=v[tri]
        return np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0])
    a,b=area_vectors(native_crown),area_vectors(crown)
    ratio=float(np.min(np.linalg.norm(b,axis=1)/np.linalg.norm(a,axis=1)))
    # Derive shared vertices from the two native meshes, including coincident UV splits.
    distances,idx=cKDTree(native_face).query(native_crown)
    rim=distances<1e-7
    rim_error=float(np.linalg.norm(crown[rim]-face[idx[rim]],axis=1).max())
    if ratio<1e-5 or np.any(np.sum(a*b,axis=1)<=0) or rim_error>1e-6:
        raise ValueError('颅顶三角面或与 KK 头壳的共边异常')
    shell=np.vstack((face,crown))
    upper=kk.Z0+.055
    angles={}
    for angle in [0,35,90]:
        theta=np.deg2rad(angle)
        view=np.column_stack((shell[:,0]*np.cos(theta)+shell[:,1]*np.sin(theta),shell[:,2]))
        outline=ConvexHull(view).vertices
        edges=np.roll(view[outline],-1,axis=0)-view[outline]
        edges/=np.linalg.norm(edges,axis=1)[:,None]
        turn=np.degrees(np.arccos(np.clip(np.sum(edges*np.roll(edges,1,axis=0),axis=1),-1,1)))
        angles[str(angle)]=float(turn[shell[outline,2]>upper].max())
    return dict(shared_rim_vertices=int(rim.sum()),max_rim_gap=rim_error,
                min_crown_area_ratio=ratio,upper_hull_max_turn_degrees=angles,
                chin_height_shift_px=float((face[native_face[:,2].argmin(),2]-native_face[:,2].min())*kk.SCALE))


def fit_reference_crown(face, crown, target):
    shell=np.vstack((face,crown))
    projected=kk.project(shell)
    top=float(projected[:,1].min())
    target_top=visible_span(target['skin'],1)[0]
    transition=float(visible_span(target['brows'],1)[0])
    rows=np.linspace(top,transition,120)
    hull=cv2.convexHull(projected.astype('float32'))[:,0]
    left,right=hull,np.roll(hull,-1,axis=0)
    segments=left[:,1]!=right[:,1]
    left,right=left[segments],right[segments]
    hull_rows=np.clip(rows,top+.5,transition)
    widths=[]
    centers=[]
    for y in hull_rows:
        hit=(np.minimum(left[:,1],right[:,1])<=y)&(np.maximum(left[:,1],right[:,1])>=y)
        a,b=left[hit],right[hit]
        x=a[:,0]+(b[:,0]-a[:,0])*(y-a[:,1])/(b[:,1]-a[:,1])
        widths.append(np.ptp(x))
        centers.append((x.min()+x.max())*.5)
    mix=smoothstep((transition-rows)/(.42*(transition-top)))
    fitted_rows=rows+(target_top-top)*mix
    target_edges=np.stack([section(target['skin'],round(y)) for y in fitted_rows])
    ratios=gaussian_filter1d(np.clip(np.ptp(target_edges,axis=1)/widths,.65,1.25),3)
    y=projected[:,1]
    center=np.interp(y,rows,centers)
    blend=np.interp(y,rows,mix)
    x_offset=(projected[:,0]-center)*(np.interp(y,rows,ratios)-1)
    x_offset+=np.interp(y,rows,target_edges.mean(1)-centers)
    shell[:,0]+=blend*x_offset/kk.SCALE
    shell[:,2]-=blend*(target_top-top)/kk.SCALE
    face[:]=shell[:len(face)]
    return shell[len(face):]


def crown_target_by_eye_spacing(target, fitted, compact=False):
    reference_eyes=np.array([center(m) for m in components(target['eyes'],2,'参考双眼')])
    fitted_eyes=np.array([center(m) for m in components(fitted['eyes'],2,'模型双眼')])
    reference_gap=np.ptp(reference_eyes[:,0])
    fitted_gap=np.ptp(fitted_eyes[:,0])
    scale=fitted_gap/reference_gap
    proportions=np.array([.96,.92]) if compact else np.ones(2)
    fit_scale=scale*proportions
    shift=fitted_eyes.mean(0)-fit_scale*reference_eyes.mean(0)
    affine=np.column_stack((np.diag(fit_scale),shift))
    size=target['skin'].shape[::-1]
    mapped={key:cv2.warpAffine(target[key].astype('uint8'),affine,size,
                               flags=cv2.INTER_NEAREST).astype(bool) for key in ('skin','brows')}
    mapped['brows']|=fitted['brows']
    return mapped, dict(reference_eye_spacing_px=reference_gap,fitted_eye_spacing_px=fitted_gap,
                        scale=scale,crown_width_height_factors=proportions.tolist(),
                        reference_eye_center=reference_eyes.mean(0).tolist(),
                        fitted_eye_center=fitted_eyes.mean(0).tolist())


def fit_geometry(args,cache,out):
    with np.load(cache/'masks.npz') as masks:
        source=dict(masks)
    reference_crown=getattr(args,'reference_crown',False)
    target,photo,registration=register(args.front,args.regions,source,eye_chin=reference_crown)
    save_guides(out,target,photo)
    semantic=kk.read(cache/'landmarks.json')
    pairs=landmarks(source,target,semantic)
    report=dict(inputs={str(p.resolve()):digest(p) for p in [args.front,args.regions]},
        template_sha256=digest(cache/'manifest.json'),registration=registration,anchors=pairs,
        code={p.name:digest(p) for p in [Path(__file__),Path(__file__).with_name('kk_front_guides.py'),Path(__file__).with_name('kk_continuous_fit.py'),BLENDER_SCRIPT]},
        optional_ears='target' if target['ears'].any() else 'template, no ear labels',
        projection=dict(origin=kk.ORIGIN.tolist(),z0=kk.Z0,pixels_per_unit=kk.SCALE),
        scope='height-registered shell, local face features and surface-fitted eyebrows; inferred cranium, original expression deltas')
    write(out/'fit_report.json',report)
    if args.guides_only:
        return
    records,seam=kk.meshes()
    method=getattr(args,'fit_method','continuous')
    report['fit_method']=method
    originals={name:rec['pos'] for name,rec in records.items()}
    before=originals['cf_O_face']
    cap=kk.read(cache/'crown.json')
    original_cap=np.asarray(cap['vertices'])
    allowed_depth=()
    if method=='native-sliders':
        from kk_native_slider_fit import fit_native_sliders
        from fit_rim import native_rim
        seam, rim_mask = native_rim(before, records['cf_O_face']['faces'])
        abdata=configured('KK_GAME')/'abdata'
        python=sys.executable
        stock=out/'native_sliders'
        subprocess.run([python,str(ROOT/'tools/extract_kk_face_sliders.py'),str(abdata),str(stock)],cwd=ROOT,check=True)
        crown,linear,native_report=fit_native_sliders(stock,records,seam,pairs,source,target,original_cap,
                                                       legacy_fit_field(pairs,seam,source,target),mesh_checks)
        if reference_crown:
            crown=fit_reference_crown(records['cf_O_face']['pos'],crown,target)
            report['reference_crown']=True
        if getattr(args,'relative_crown',False):
            fitted,_=kk.native_features(records)
            mapped,ratios=crown_target_by_eye_spacing(target,fitted,args.relative_crown=='compact')
            crown=fit_reference_crown(records['cf_O_face']['pos'],crown,mapped)
            report['relative_crown']=ratios
        cap['vertices']=crown.tolist()
        allowed_depth=tuple(records)
        np.savez_compressed(out/'slider_key_transforms.npz',**linear)
        report['native_sliders']=native_report
        report['scope']='stock KK shape sliders, legacy chin, retained neck contacts; native expression deltas baked with skinning'
        write(out/'slider_parameters.json',native_report)
    else:
        move=legacy_fit_field(pairs,seam,source,target) if method=='legacy-v2' else fit_field(pairs,seam,source,target,cache)
        for name,rec in records.items():
            rec['pos']=rec['pos'].astype(float).copy() if name=='cf_O_mayuge' else move(rec['pos'])
        if hasattr(move,'adapt_face_depth'):
            records['cf_O_face']['pos']=move.adapt_face_depth(before,records['cf_O_face']['pos'])
        if hasattr(move,'adapt_ears'):
            records['cf_O_face']['pos']=move.adapt_ears(before,records['cf_O_face']['pos'])
        native_shell=np.vstack((before,original_cap))
        round_cranium(records['cf_O_face']['pos'],target['skin'],native_shell)
        cap['vertices']=round_cranium(move(original_cap),target['skin'],native_shell).tolist()
        _,face_depth=kk.raster(records,['cf_O_face'])
        fit_brows(records['cf_O_mayuge'],source['brows'],target['brows'],face_depth)
        allowed_depth=getattr(move,'allowed_depth',())
        if hasattr(move,'diagnostics'):
            report['continuous_field']=move.diagnostics
    actual,_=kk.native_features(records)
    write(out/'crown.json',cap)
    shutil.copyfile(cache/'weights.json',out/'weights.json')
    face=records['cf_O_face']['pos']
    dist,idx=cKDTree(before).query(seam)
    if method=='native-sliders' and not np.array_equal(before[rim_mask],face[rim_mask]):
        raise ValueError('原生颈口或 UV 分缝顶点发生变化')
    if len(seam)!=(26 if method=='native-sliders' else 24) or dist.max()>2e-6 or not np.array_equal(before[idx],face[idx]):
        raise ValueError('颈口接缝检查失败')
    report['protected_seam_positions']=len(idx)
    report['skull']=check_skull(face,np.asarray(cap['vertices']),before,original_cap,cap['faces'])
    report['geometry']=mesh_checks(records,originals,allowed_depth)
    if method=='continuous' and any(v['normals_turned_over_90deg'] or v['minimum_area_ratio']<.01 for v in report['geometry'].values()):
        write(out/'fit_report.json',report)
        bad={n:v for n,v in report['geometry'].items() if v['normals_turned_over_90deg'] or v['minimum_area_ratio']<.01}
        raise ValueError('连续拟合出现过大的局部面转向或面积压缩，已停止输出：'+str(bad))
    report['metrics']=measure(source,target,actual,photo,records,semantic,out)
    write(out/'fit_report.json',report)
    np.savez_compressed(out/'neutral_positions.npz',**{n:r['pos'] for n,r in records.items()})
    from shape_arrays import export
    export(ROOT,out)
    return method


def build(args,cache,out):
    method=fit_geometry(args,cache,out)
    if args.guides_only:
        return
    blender = args.blender or str(configured('BLENDER_EXE'))
    with (out/'blender.log').open('w',encoding='utf8') as log:
        result=subprocess.run([str(blender),'--factory-startup','-b','-t','8','--python-exit-code','1',
                   '--python',str(BLENDER_SCRIPT)],cwd=ROOT,env=dict(os.environ,STB_PHOTO01_OUTPUT=str(out),KK_PMX_EXPORT=str(configured('KK_PMX_EXPORT')),
                   STB_KK_NATIVE_CROWN=str(cache/'crown.json')),
                   stdout=log,stderr=subprocess.STDOUT)
    if result.returncode or not (out/'reload.json').is_file():
        raise RuntimeError((out/'blender.log').read_text(encoding='utf8',errors='replace')[-3000:])
    (out/'kk_photo01_neutral.blend').rename(out/'head.blend')
    if method=='native-sliders':
        with (out/'open_shell.log').open('w',encoding='utf8') as log:
            subprocess.run([str(blender),'-b','-t','8','--python-exit-code','1',
                            '-P',str(ROOT/'tools/finalize_kk_neutral_open_shell.py'),'--',str(out)],
                           cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    panel(out,open_shell=method=='native-sliders')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--front',type=Path,required=True,help='正面参考图')
    parser.add_argument('--regions',type=Path,required=True,help='同构图语义分区图')
    parser.add_argument('--out',type=Path,required=True,help='新版本目录')
    parser.add_argument('--template',type=Path,default=ROOT/'cache/kk_neutral_template_v01')
    parser.add_argument('--blender',type=Path)
    parser.add_argument('--guides-only',action='store_true',help='仅输出配准、标点及二维审查图')
    parser.add_argument('--fit-method',choices=['continuous','legacy-v2','native-sliders'],default='continuous')
    parser.add_argument('--reference-crown',action='store_true',help='试验：按眼位与下巴配准并拟合颅顶轮廓')
    parser.add_argument('--relative-crown',choices=['reference','compact'],help='试验：按模型眼距局部拟合颅顶')
    args=parser.parse_args()
    if (args.reference_crown or args.relative_crown) and args.fit_method!='native-sliders':
        parser.error('颅顶拟合试验需要 --fit-method native-sliders')
    if args.reference_crown and args.relative_crown:
        parser.error('一次只能启用一种颅顶拟合试验')
    dest=args.out.resolve()
    if dest.exists() or args.template.resolve().is_relative_to(dest) or dest.is_relative_to(args.template.resolve()):
        parser.error('输出须为新的独立版本目录')
    cache=template(args.template)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest.parent,prefix='.kk-neutral-') as work:
        stage=Path(work)/'result'
        stage.mkdir()
        build(args,cache,stage)
        stage.rename(dest)
    print(dest)


if __name__=='__main__':
    main()
