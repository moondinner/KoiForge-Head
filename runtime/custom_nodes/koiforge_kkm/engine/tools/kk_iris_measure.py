"""Infer full iris ellipse from unoccluded arcs; never size by the visible box."""
import cv2,numpy as np
from scipy.optimize import least_squares

def iris_colour_region(photo,eye):
    """Join aligned iris colour islands separated by dark bands/highlights.

    Hue is not an identity filter: one iris can contain both blue and amber or
    green. Keep substantial spatially aligned islands, never the whole eye box.
    """
    hsv=cv2.cvtColor(np.asarray(photo),cv2.COLOR_RGB2HSV)
    interior=cv2.erode(eye.astype('uint8'),np.ones((3,3),np.uint8)).astype(bool)
    colour=interior&(hsv[:,:,1]>60)&(hsv[:,:,2]>35)
    n,labels,stats,_=cv2.connectedComponentsWithStats(colour.astype('uint8'))
    if n<2:raise ValueError('虹膜颜色无法可靠分离，需要清晰虹膜参考；不再按眼裂比例猜尺寸')
    largest=1+int(np.argmax(stats[1:,cv2.CC_STAT_AREA]))
    minimum=max(16,.08*stats[largest,cv2.CC_STAT_AREA])
    candidates=[i for i in range(1,n) if stats[i,cv2.CC_STAT_AREA]>=minimum]
    selected={largest};ey=np.nonzero(eye)[0];gap_limit=.25*np.ptp(ey)
    changed=True
    while changed:
        changed=False
        for i in candidates:
            if i in selected:continue
            x,y,w,h,_=stats[i]
            for j in tuple(selected):
                a,b,c,d,_=stats[j]
                overlap=max(0,min(x+w,a+c)-max(x,a))/max(1,min(w,c))
                gap=max(0,max(y,b)-min(y+h,b+d))
                if overlap>=.5 and gap<=gap_limit:
                    selected.add(i);changed=True;break
    region=np.isin(labels,list(selected));y,x=np.nonzero(region)
    if len(x)<16 or np.ptp(x)<5 or np.ptp(y)<5:raise ValueError('虹膜有效像素不足，需更清晰参考')
    return region,{'colour_components_retained':len(selected),
                   'component_areas':[int(stats[i,cv2.CC_STAT_AREA]) for i in sorted(selected)],
                   'hue_filter':'none; multicolour iris retained',
                   'method':'significant colour islands with horizontal overlap and bounded vertical gap'}

def sclera_labels(regions, registration, shape):
    """Project the sky blue sclera. Both cyan shades map to the legacy eye class."""
    from PIL import Image,ImageOps
    with Image.open(regions) as im:
        rgb=np.asarray(ImageOps.exif_transpose(im).convert('RGB'))
    r,g,b=rgb.transpose(2,0,1)
    white=(r<25)&(g>165)&(g<216)&(b>230)
    if not white.any():return None
    sx,sy=np.array(registration['source_size'])/np.array(white.shape[::-1])
    transform=np.array(registration['source_to_camera'])@np.array(
        [[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1]])
    return cv2.warpAffine(white.astype('uint8'),transform,shape[::-1],flags=cv2.INTER_NEAREST).astype(bool)


def fit_source_arc(photo,region,eye,*,sclera=None,use_aperture=False):
    """Never move the measured rim. Recover sides only where sclera is visible."""
    marked=None if sclera is None else sclera&eye
    labelled=marked is not None and marked.sum()>=max(16,.03*eye.sum())
    try:
        fit,checks=fit_visible_arc(region,eye,use_aperture=use_aperture)
        checks['rim_filter']='eye_distance'
    except ValueError as original:
        # Legacy masks may omit sclera. A narrow fringe supplies evidence only,
        # never new iris pixels or a new contour.
        rgb=np.asarray(photo)
        white=~region & (rgb.min(axis=2)>145) & (np.ptp(rgb,axis=2)<55)
        if labelled:white &= marked
        try:
            fit,checks=fit_visible_arc(region,eye,use_aperture=use_aperture,side_white=white)
        except ValueError as recovery:
            raise ValueError(f'{original}；眼白侧弧复核失败：{recovery}') from recovery
        checks.update(rim_filter='sclera_sides',initial_rejection=str(original))
    checks['sclera_label']=bool(labelled)
    return fit,checks


def fit_visible_arc(region,eye,*,use_aperture=False,side_white=None):
    curves,_=cv2.findContours(region.astype('uint8'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
    # Convex iris rim includes edge highlights; discard the eyelid intersection.
    hull=cv2.convexHull(np.concatenate(curves));filled=np.zeros_like(region,dtype='uint8');cv2.fillConvexPoly(filled,hull,1)
    rim=cv2.findContours(filled,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)[0][0][:,0]
    distance=cv2.distanceTransform(eye.astype('uint8'),cv2.DIST_L2,5)
    ry,rx=np.nonzero(region);margin=max(4,.12*min(np.ptp(rx),np.ptp(ry)))
    x0,y0=rim.T
    keep=distance[y0,x0]>margin
    if side_white is not None:
        # Look outwards along the row, never across the top or bottom lid.
        mid=(float(rx.min())+rx.max())/2
        sign=np.where(x0<mid,-1,1)
        steps=np.arange(1,int(margin)+1)
        xx=np.clip(x0[:,None]+sign[:,None]*steps,0,eye.shape[1]-1)
        yy=y0[:,None]
        fringe=cv2.dilate(eye.astype('uint8'),np.ones((1,2*int(margin)+1),np.uint8))
        inside=np.logical_and.accumulate(fringe[yy,xx]>0,axis=1)
        supported=(side_white[yy,xx]&inside).sum(axis=1)>=max(3,int(margin*.35))
        vertical=cv2.erode(fringe,np.ones((2*int(margin)+1,1),np.uint8))
        keep |= supported & (vertical[y0,x0]>0) & (abs(x0-mid)>.30*np.ptp(rx))
        if min(np.sum(keep&(sign==s)) for s in (-1,1))<10:
            raise ValueError('双侧有效弧不足')
    pts=rim[keep].astype(float)
    if len(pts)<25:raise ValueError('虹膜无遮挡弧段不足，请检查原图虹膜与眼裂分区')
    y,x=np.nonzero(region);w=float(np.ptp(x));h=float(np.ptp(y));cx=(x.min()+x.max())/2;cy=(y.min()+y.max())/2
    def residual(v,p):return (np.sqrt(((p[:,0]-v[0])/v[2])**2+((p[:,1]-v[1])/v[3])**2)-1)*min(v[2:])
    bounds=([cx-w*.5,cy-h*.8,w*.35,h*.35],[cx+w*.5,cy+h*.5,w*1.2,h*2.0])
    def solve(p,start):return least_squares(residual,start,args=(p,),bounds=bounds,loss='soft_l1',f_scale=1.).x
    fit=solve(pts,[cx,cy,w/2,h/2])
    arc_fit=fit.copy()
    aperture_checks={}
    if use_aperture:
        # Use both sides of the observed rim. Eye-mask pixels outside the
        # aperture carry no information about the hidden ellipse.
        rows,cols=np.nonzero(distance>1.5)
        inside=filled[rows,cols].astype(bool)
        samples=np.column_stack((cols,rows))
        def overlap(v):
            predicted=residual(v,samples)<=0
            return float(np.count_nonzero(predicted&inside)/np.count_nonzero(predicted|inside))
        # Penalize uncovered iris and intrusion into visible sclera. The hull
        # bridges highlights, while the inset removes anti-aliased eyelid edges.
        def objective(v):
            signed=residual(v,samples)
            mismatch=np.maximum(0,np.where(inside,signed,-signed)-.35)
            return np.r_[residual(v,pts),mismatch*.65]
        candidate=least_squares(objective,fit,bounds=bounds,loss='soft_l1',f_scale=1.).x
        before=overlap(fit)
        if overlap(candidate)>=before:
            fit=candidate
        aperture_checks={'visible_iou_initial':before,'visible_iou_final':overlap(fit),
                         'aperture_samples':len(rows)}
    angles=np.sort(np.mod(np.arctan2((pts[:,1]-fit[1])/fit[3],(pts[:,0]-fit[0])/fit[2]),2*np.pi))
    coverage=2*np.pi-np.max(np.diff(np.r_[angles,angles[0]+2*np.pi]));error=float(np.percentile(abs(residual(fit,pts)),90))
    # Interleaved samples detect unstable solutions without removing an entire arc.
    variants=np.array([solve(pts[i::3],fit) for i in range(3)])
    instability=float(np.max(abs(variants[:,2:]-fit[2:])/fit[2:]))
    bound_fraction=np.minimum(fit-np.array(bounds[0]),np.array(bounds[1])-fit)/(np.array(bounds[1])-bounds[0])
    if use_aperture and not np.array_equal(arc_fit,fit) and (
            np.min(bound_fraction)<.005 or coverage<np.radians(150) or error>3 or instability>.08):
        # A better silhouette can still imply an implausible hidden radius.
        # Recheck the original arc independently, including all rejection gates.
        original,checks=fit_visible_arc(region,eye,side_white=side_white)
        return original,{**checks,**aperture_checks,'visible_iou_final':before,
                         'aperture_refinement':'rejected_unstable'}
    if np.min(bound_fraction)<.005:
        raise ValueError('虹膜椭圆触及拟合边界，可能只识别到局部色块；停止校准，禁止使用退化椭圆')
    if coverage<np.radians(150) or error>3 or instability>.08:
        raise ValueError(f'虹膜遮挡后的椭圆推算不稳定（弧度{np.degrees(coverage):.1f}，残差{error:.2f}px，波动{instability:.3f}），需完整虹膜校准；禁止退回可见包围框')
    return fit,{**aperture_checks,'unoccluded_arc_points':len(pts),'arc_coverage_degrees':float(np.degrees(coverage)),'p90_fit_error_px':error,'resampling_radius_variation':instability,'estimated_hidden_top_px':float(max(0,y.min()-(fit[1]-fit[3]))),'model':'axis-aligned ellipse fitted to rim away from eyelid; hidden extent inferred, visual review required'}

def measure_iris(photo,eye,*,sclera=None):
    region,segmentation=iris_colour_region(photo,eye);y,x=np.nonzero(region)
    width=float(np.ptp(x));height=float(np.ptp(y))
    fitted,checks=fit_source_arc(photo,region,eye,sclera=sclera)
    checks['segmentation']=segmentation
    return {'center_camera':fitted[:2].tolist(),'radii_camera':fitted[2:].tolist(),'full_width_px':float(2*fitted[2]),'full_height_px':float(2*fitted[3]),'visible_width_px':width,'visible_height_px':height,'pixels':len(x),'occlusion_checks':checks,'vertical_and_pupil_alignment':'full iris inferred from visible arc, not visible bounding box; visual review required','method':'exclude eyelid-contact boundary and fit complete ellipse to remaining iris arc'}

def check_width(measurement,radius,scale):
    ratio=2*radius*scale/measurement['full_width_px']
    if not .93<=ratio<=1.07:raise ValueError(f'虹膜宽度与遮挡校正后的完整轮廓不符：{ratio:.1%}，停止烘焙')
    return ratio
