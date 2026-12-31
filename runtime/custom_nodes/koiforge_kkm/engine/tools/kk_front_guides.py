"""Register a front-view drawing and its semantic color labels to the KK camera."""
import math
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from PIL import Image, ImageOps

from kk_neutral_template import kk, components, contours, center

PALETTE = {'background':'#ffffff', **kk.COLORS}
NAMES = list(PALETTE)


def visible_span(mask, axis):
    pos=np.flatnonzero(np.any(mask, axis=axis))
    if not len(pos):
        raise ValueError('空分区没有可见范围')
    return pos[[0,-1]]


def exclude_outlined_neck(ids):
    """An outlined label image can give the neck its own island of face colour."""
    skin=NAMES.index('skin')
    _,parts,stats,_=cv2.connectedComponentsWithStats((ids==skin).astype('uint8'))
    large=np.flatnonzero(stats[1:,cv2.CC_STAT_AREA] >= max(1,.02*np.count_nonzero(ids==skin)))+1
    if len(large)<2:
        return ids,None

    eyes=components(ids==NAMES.index('eyes'),2,'双眼')
    mouth=components(ids==NAMES.index('mouth'),1,'嘴部')[0]
    features=[tuple(center(mask)) for mask in [*eyes,mouth]]
    for part in large:
        outline=max(contours(parts==part),key=cv2.contourArea)
        if not all(cv2.pointPolygonTest(outline,p,False)>=0 for p in features):
            continue
        _,y,w,h,_=stats[part]
        chin_y=y+h-1
        chin_x=round(np.median(np.where(parts[chin_y]==part)[0]))
        # Only remove another large island immediately under the outlined chin.
        # This also works when shoulders are wider than the face or touch the frame.
        gap=max(3,round(.025*w))
        below=parts[chin_y+1:chin_y+1+gap,max(0,chin_x-gap):chin_x+gap+1]
        neck=next((i for i in large if stats[i,1]>features[-1][1]
                   and stats[i,1]+stats[i,3]>chin_y+gap and np.any(below==i)),None)
        if neck is None:
            continue
        face=np.zeros_like(ids)
        cv2.drawContours(face,[outline],-1,1,cv2.FILLED)
        result=np.where(face,ids,0).astype(ids.dtype)
        ear=NAMES.index('ears')
        if (ids==ear).any():
            for mask in components(ids==ear,2,'双耳'):
                result[mask & (face==0)]=ear
        return result,dict(method='outlined_jaw',working_size=[ids.shape[1],ids.shape[0]],
                           chin_xy=[chin_x,int(chin_y)],removed_pixels=int(np.count_nonzero((ids!=0)&(result==0))))
    return ids,None


def read_pair(reference, regions):
    with Image.open(reference) as im:
        front=ImageOps.exif_transpose(im).convert('RGB')
    with Image.open(regions) as im:
        labels=ImageOps.exif_transpose(im).convert('RGB')
    w,h=front.size
    if abs(labels.width/labels.height/(w/h)-1)>.005:
        raise ValueError('正面图与分区图宽高比不同，请提供同构图素材')
    factor=min(1.,1600/max(front.size))
    size=(round(w*factor),round(h*factor))
    rgb=np.asarray(labels.resize(size,Image.Resampling.NEAREST)).astype(np.float32)
    colors=[list(bytes.fromhex(c[1:])) for c in PALETTE.values()]
    dist=np.full(rgb.shape[:2],np.inf,np.float32)
    ids=np.zeros(rgb.shape[:2],np.uint8)
    for i,col in enumerate(colors):
        d=np.sum((rgb-np.asarray(col,np.float32))**2,axis=2)
        better=d<dist
        ids[better]=i
        np.minimum(dist,d,out=dist)
    fg=ids!=0
    if not fg.any() or np.mean(dist[fg]<75**2)<.85:
        raise ValueError('分区图颜色与规定色板差异过大，请使用语义分区图')
    ids,cleanup=exclude_outlined_neck(ids)
    # After jaw extraction the ears can be separated by the width of the ink line.
    main=ids!=0 if cleanup else components(ids!=0,1,'头部')[0]
    ids[~main]=0
    if any(main[edge].any() for edge in (0,-1)) or main[:,[0,-1]].any():
        raise ValueError('头部轮廓触及画布边缘，需要包含完整头顶和下巴')
    return np.asarray(front.resize(size,Image.Resampling.LANCZOS)),ids,(w,h),cleanup


def register(reference, regions, native, eye_chin=False):
    photo, ids, original_size,cleanup=read_pair(reference,regions)
    eyes=components(ids==NAMES.index('eyes'),2,'双眼')
    c=np.stack([center(eye) for eye in eyes])
    span=c[1]-c[0]
    roll=math.degrees(math.atan2(span[1],span[0]))
    if abs(roll)>30:
        raise ValueError('请使用接近平视的正面参考')
    head=(ids!=0)&(ids!=NAMES.index('ears'))
    outline=max(contours(head),key=cv2.contourArea)[:,0].astype(float)
    rot=cv2.getRotationMatrix2D(tuple(c.mean(0)),roll,1.)
    native_width=np.diff(visible_span(native['skin'],0))[0]
    top,chin=visible_span(native['skin'],1)
    upright=cv2.transform(outline[None],rot)[0]
    eye_center=np.mean([center(m) for m in components(native['eyes'],2,'KK 双眼')],0)
    factor=((chin-eye_center[1])/(upright[:,1].max()-c.mean(0)[1])
            if eye_chin else (chin-top)/np.ptp(upright[:,1]))
    affine=cv2.getRotationMatrix2D(tuple(c.mean(0)),roll,factor)
    affine[0,2]+=eye_center[0]-c.mean(0)[0]
    affine[1,2]+=chin-cv2.transform(outline[None],affine)[0,:,1].max()
    canvas=(kk.N,kk.N)
    aligned=cv2.warpAffine(ids,affine,canvas,flags=cv2.INTER_NEAREST)
    projected=cv2.transform(outline.astype('float32')[None],affine)[0]
    if projected.min()<1 or projected.max()>kk.N-2:
        raise ValueError('按双眼与头高配准后，头部轮廓超出相机视野。请查看上游的五官分区，核对眼位及下颌以下是否仍有颈肩色块。')
    photo=cv2.warpAffine(photo,affine,canvas,flags=cv2.INTER_CUBIC,borderValue=(255,255,255))
    # Ink attached to a coloured eyebrow often includes its fine outer tip.
    brow_id,ink_id=(NAMES.index(k) for k in ('brows','lashes'))
    _,ink_parts,stats,_=cv2.connectedComponentsWithStats(np.isin(aligned,[brow_id,ink_id]).astype('uint8'))
    eye_masks=components(aligned==NAMES.index('eyes'),2,'双眼')
    for brow,eye_mask in zip(components(aligned==brow_id,2,'双眉'),eye_masks):
        labels=ink_parts[brow & (aligned==brow_id)]
        part=int(np.bincount(labels).argmax())
        _,y,w,h,_=stats[part]
        eye_top=visible_span(eye_mask,1)[0]
        if w<.41*native_width and y+h<eye_top and h<.15*native_width:
            aligned[ink_parts==part]=brow_id
    target={key:aligned==i for i,key in enumerate(NAMES) if i}
    # The face must come from its own semantic region. Unioning every non-ear
    # colour also includes the black outline around each ear (classified as
    # lashes), intermittently pulling the face silhouette out to the ear rim.
    target['skin']=components(target['skin'],1,'脸部')[0]
    if eye_chin:
        yy,xx=np.ogrid[:aligned.shape[0],:aligned.shape[1]]
        target['mouth']&=(yy>center(target['nose'])[1]) & (np.abs(xx-eye_center[0])<.18*native_width)
    for name,count in [('eyes',2),('brows',2),('nose',1),('mouth',1)]:
        target[name]=np.logical_or.reduce(components(target[name],count,name))
    if target['ears'].any():
        target['ears']=np.logical_or.reduce(components(target['ears'],2,'双耳'))
    # Reject swapped colors and marks missing from the central face.
    ey=np.mean([center(m) for m in components(target['eyes'],2,'双眼')],axis=0)
    brow=center(target['brows'])
    nose=center(target['nose'])
    mouth=center(target['mouth'])
    if not (brow[1]<ey[1]<nose[1]<mouth[1]<visible_span(target['skin'],1)[1]):
        raise ValueError('眉、眼、鼻、口与下巴的分区次序异常')
    if any(abs(p[0]-ey[0])>.18*native_width for p in (nose,mouth)):
        raise ValueError('鼻口分区偏离正面中线')
    # Include the half-pixel shift from the initial Pillow resize.
    sx,sy=np.array(ids.shape[::-1])/original_size
    resize=np.array([[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1]])
    return target,photo,dict(source_size=list(original_size),source_to_camera=(affine@resize).tolist(),
                             eye_line_degrees=roll,scale_basis='eye_to_chin' if eye_chin else 'crown_to_chin',source_scale=float(factor),
                             template_eye_center=eye_center.tolist(),neck_cleanup=cleanup)


def save_guides(directory, masks, photo):
    svg=ET.Element('svg',xmlns='http://www.w3.org/2000/svg',viewBox=f'0 0 {kk.N} {kk.N}')
    overlay=photo.copy()
    for name in kk.COLORS:
        for i,curve in enumerate(sorted(contours(masks[name]),key=cv2.contourArea,reverse=True)):
            if cv2.contourArea(curve)<1:
                continue
            pts=cv2.approxPolyDP(curve,.8,True)[:,0]
            path='M '+' L '.join(f'{x} {y}' for x,y in pts)+' Z'
            ET.SubElement(svg,'path',id=f'{name}_{i}',d=path,fill=kk.COLORS[name])
            cv2.polylines(overlay,[pts],True,(16,146,116),2,cv2.LINE_AA)
    ET.ElementTree(svg).write(directory/'guides.svg',encoding='utf-8')
    Image.fromarray(overlay).save(directory/'guides_overlay.jpg',quality=94)
    Image.fromarray(photo).save(directory/'registered_front.png')

