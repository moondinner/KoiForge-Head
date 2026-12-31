"""Reproject a frontal cranial contour in the source portrait's coordinate frame."""
import numpy as np
from scipy.ndimage import label, find_objects, median_filter, binary_dilation

PALETTE=np.array([list(bytes.fromhex(c)) for c in
                  ('ffffff','ff80a0','ffff00','00ffff','00ff00','000000','0000ff','ff0000')],np.uint8)

def classes(rgb):
    ids=np.zeros(rgb.shape[:2],np.uint8)
    best=np.full(ids.shape,3*256**2,np.int32)
    for k,c in enumerate(PALETTE):
        d=((rgb.astype(np.int32)-c)**2).sum(2,dtype=np.int32)
        ids[d<best]=k
        np.minimum(best,d,out=best)
    return ids

def regions(bits,count):
    lab,n=label(bits,np.ones((3,3)))
    if n<count:
        raise ValueError('分区缺少独立的双眼、眉或耳朵，请复核基础分区')
    idx=np.argsort(-np.bincount(lab.ravel())[1:])[:count]
    boxes=find_objects(lab)
    return sorted([boxes[i] for i in idx],key=lambda b:b[1].start)

def limits(a,cut):
    mask=a[:,:,1]<cut
    yy=np.flatnonzero(mask.any(1))
    if not len(yy):raise ValueError('未找到光头边缘')
    yy=max(np.split(yy,np.flatnonzero(np.diff(yy)>1)+1),key=len)
    if len(yy)<80:raise ValueError('光头图轮廓过小或断开')
    sides=[mask[yy].argmax(1)+.5,mask.shape[1]-mask[yy,::-1].argmax(1)-.5]
    for side in sides:
        med=median_filter(side,3,mode='nearest')
        np.copyto(side,med,where=abs(side-med)>4)
    return np.stack([np.c_[s,yy+.5] for s in sides])

def eye_centres(im,contour,anchors,scale,cut,original_chin):
    """Use identical photometric features in both drawings, including lash weight."""
    gap=anchors[1,0]-anchors[0,0]
    mid=anchors[:,0].mean()
    top,chin=contour[0,[0,-1],1]
    mid2=np.median(contour[:,:,0].mean(0))
    predicted=chin-(original_chin-anchors[:,1].mean())*scale
    if not (.3<(predicted-top)/(chin-top)<.85):
        raise ValueError('光头图头部比例异常')
    points=[]
    for x,y in anchors:
        cx=mid2+(x-mid)*scale
        dx,dy=.34*gap*scale,.24*gap*scale
        l,r=max(0,int(cx-dx)),int(cx+dx)
        t,b=max(0,int(predicted-dy)),int(predicted+dy)
        crop=im[t:b,l:r].astype(float)
        weight=np.maximum(0,cut-25-crop.mean(2))**2
        if np.count_nonzero(weight)<10:raise ValueError('双眼定位失败，请检查参考图或提供校准点')
        points.append([l+.5+np.average(np.arange(weight.shape[1]),weights=weight.sum(0)),
                       t+.5+np.average(np.arange(weight.shape[0]),weights=weight.sum(1))])
    if abs(points[0][1]-points[1][1])>.12*gap*scale:
        raise ValueError('双眼不水平，请使用正视图')
    return np.array(points)

def registration(ids,base,second,first,v2,cut):
    eyes=regions(ids==3,2)
    anchors=np.array([[(b.start+b.stop)*.5,(a.start+a.stop)*.5] for a,b in eyes])
    y0=base[0,0,1]-.5
    h=anchors[:,1].mean()-y0
    mid=anchors[:,0].mean()
    gap=anchors[1,0]-anchors[0,0]
    if h<50 or gap<.21*h or gap>1.45*h or abs(np.diff(anchors[:,1])[0])>.14*h:
        raise ValueError('双眼定位异常，需要正面且与基础分区对齐的光头图')
    # Estimate the second eye line from paired dark iris/lash masses. Use the
    # original jaw-to-eye proportion to constrain the search, not a fixed canvas.
    def upper_width(contour):
        edges=contour[1,:,0]-contour[0,:,0]
        return np.median(edges[round(len(edges)*.34):round(len(edges)*.57)])
    oldw=upper_width(base)
    w=upper_width(second)
    if min(oldw,w)<32:raise ValueError('额头轮廓不完整')
    scale=w/oldw
    src=eye_centres(first,base,anchors,1,cut,base[0,-1,1])
    dst=eye_centres(v2,second,anchors,scale,cut,base[0,-1,1])
    factor=(src[1,0]-src[0,0])/(dst[1,0]-dst[0,0])
    if not .78<factor*scale<1.20:
        raise ValueError('双眼配准后额宽比例异常，请检查素材或改用手动校准')
    offset=src.mean(0)-factor*dst.mean(0)
    ears=regions(ids==2,2)
    end=round(min(min(e[0].start for e in ears)-.006*h, y0+.94*h))
    if end<y0+.72*h:raise ValueError('耳根超出融合区，请复核基础分区')
    return dict(curve='relative',transforms=[[1,0,0,1,0,0],[factor,0,0,factor,*offset]],
                origin=[float(mid),float(y0)],unit=float(h/304),join=end)

def resolve(a,b,ids,params,cut,strength):
    raw=[limits(im,cut) for im in (a,b)]
    p=params or registration(ids,*raw,a,b,cut)
    auto=p.get('curve')=='relative'
    m,n=[np.array(v).reshape(3,2) for v in p['transforms']]
    if not np.isfinite([m,n]).all():raise ValueError('无效校准')
    inv=np.linalg.inv(m[:2])
    # Subpixel quantization is part of the registered drawing convention.
    sec=[(np.round(x@mat[:2]+mat[2],2)-m[2])@inv for x,mat in zip(raw,[m,n])]
    cx,base=p['origin']
    u=p['unit']
    join=int(p['join'])
    cap=base+.35*u
    upper=base+137*u
    lower=min(base+252*u,join-20*u)
    if not (0<u and 0<cap<upper<lower<join<len(a) and 0<cx<a.shape[1]):
        raise ValueError('校准范围无效')
    def smooth(i,k,y,r=5):
        r=round(r) if not auto else round(r*u)
        at=sec[i][k]
        pos=np.arange(-r,r+1)
        return float(np.average(np.interp(y+pos,at[:,1],at[:,0]),weights=r+1-abs(pos)))
    ref=base+222*u
    shift=sum(smooth(0,k,ref)-smooth(1,k,ref) for k in (0,1))*.5
    def v2(k,y):return smooth(1,k,y)+shift
    def old(k,y):return smooth(0,k,y) if auto else smooth(0,k,y,min(5,max(0,int((join-y)/u))))
    def ease(t):
        t=np.clip(t,0,1)
        return t*t*t*(10+t*(-15+6*t))
    def mix(x,y,t):return x+(y-x)*t
    def bez(a,b,c,d,t):return a*(1-t)**3+3*b*t*(1-t)**2+3*c*t*t*(1-t)+d*t**3
    def target(k,y):
        if auto:
            # Blend displacements, so identical references result in an identity warp.
            weight=ease((y-cap)/(upper-cap))*ease((join-y)/(join-lower))
            return mix(old(k,y),v2(k,y),weight)
        if y<upper:
            s=(y-cap)/u
            side=2*k-1
            arc=old(k,y)-side*s*u*(.43-.001*s)*ease((s-1.65)/5)
            edge=v2(k,upper)
            slope=(v2(k,upper+5*u)-v2(k,upper-5*u))/(10*u)
            lo,hi=0,1
            for _ in range(32):
                t=(lo+hi)/2
                if bez(cap,cap,upper-66*u,upper,t)<y:lo=t
                else:hi=t
            tip=cx+.35*u
            dome=bez(tip,tip+side*105*u,edge-slope*66*u,edge,hi)
            return mix(arc,dome,ease((s-13.65)/29))
        if y<=lower:return v2(k,y)
        start,stop=v2(k,lower),old(k,join)
        length=join-lower
        t=(y-lower)/length
        s0=(v2(k,lower+3*u)-v2(k,lower-3*u))/(6*u)
        s1=(old(k,join)-old(k,join-7*u))/(7*u)
        if abs(stop-start)<1e-6 or abs(s0+s1)<1e-6 or s0*s1<0 or (s0+s1)*(stop-start)<0:
            return mix(start,stop,ease(t))
        degree=max(1.01,length*(s0+s1)/(stop-start))
        return start+(stop-start)*(s0*(1-(1-t)**degree)+s1*t**degree)/(s0+s1)
    protect=np.zeros_like(ids,bool)
    for cls in (3,4):
        for rows,cols in regions(ids==cls,2):
            protect[rows,cols]=True
    protect=binary_dilation(protect,iterations=max(1,round(3*u)))
    result=a.copy()
    strips=[]
    for j in range(round(base+3*u),join):
        y=j+.5
        bounds=[]
        for k in (0,1):
            side=2*k-1
            start=old(k,y)
            end=mix(start,target(k,y),strength)
            inner=mix(cx+side*10*u,cx+(-153 if k==0 else 159)*u,ease(((y-base)/u-72)/135))
            if auto:
                inner=cx+side*max(0,min(abs(inner-cx),side*(end-cx)-10*u))
                face=np.flatnonzero(protect[j])
                if len(face):inner=max(inner,face[-1]+1) if k else min(inner,face[0])
            reach=side*(end-inner)
            if reach<=4*u or not np.isfinite(end) or not 1<end<a.shape[1]-1:
                raise ValueError('融合区域将碰到眼眉，请降低融合强度或检查双图定位')
            bounds.append((start,end,inner))
            i=np.arange(max(0,int(end-90*u-reach)),min(a.shape[1],int(end+90*u+reach)+1))
            inside=side*(end-i-.5)
            keep=(inside<reach)&(inside>=-85*u)
            i,inside=i[keep],inside[keep]
            shift_ratio=(1-ease((inside-4*u)/(reach-4*u)))*ease((inside+85*u)/(65*u))
            source=i-(end-start)*shift_ratio
            idx=np.floor(source).astype(int)
            t=(source-idx)[:,None]
            v,w,x,z=[a[j,np.clip(idx+o,0,a.shape[1]-1)].astype(float) for o in (-1,0,1,2)]
            values=w+.5*t*(x-v+t*(2*v-5*w+4*x-z+t*(3*(w-x)+z-v)))
            result[j,i]=np.clip(np.floor(values+.5),0,255)
        strips.append((j,bounds))
    if not np.array_equal(result[protect],a[protect]):
        raise ValueError('检测到眉眼发生变化，请检查分区')
    return result,strips,p

def partition(result,ids,strips,cut):
    combo=ids.copy()
    for j,(left,right) in strips:
        if all(abs(a-b)<1.e-7 for a,b,_ in (left,right)):continue
        line=np.flatnonzero(result[j,:,1]<cut)
        if len(line)<2:raise ValueError('组合轮廓断开')
        l,r=line[[0,-1]]
        x=np.arange(result.shape[1])
        side=(x<left[2])|(x>right[2])
        combo[j,side]=((x>=l)&(x<=r))[side]
    if np.any((ids!=combo)&np.isin(ids,[2,3,4,6])):
        raise ValueError('组合区越过五官或耳朵，请检查双图')
    return PALETTE[combo]
