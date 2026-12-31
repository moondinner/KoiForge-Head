"""Compare eye openings and pupil artwork in the same frontal render coordinates."""
import json

import cv2
import numpy as np
from PIL import Image

from kk_front_guides import register
from kk_iris_measure import iris_colour_region, measure_iris
from kk_neutral_template import ROOT, components


def pupil_features(rgb, aperture):
    """Measure a distinct dark pupil. Leave indistinct or cropped shapes unscored."""
    try:
        iris,_=iris_colour_region(rgb,aperture)
    except ValueError:
        return None
    y,x=np.nonzero(iris)
    points=np.column_stack((x,y)).astype('int32')
    hull=np.zeros(aperture.shape,dtype='uint8')
    cv2.fillConvexPoly(hull,cv2.convexHull(points),1)
    cx,cy=np.median(x),np.median(y)
    width,height=np.ptp(x),np.ptp(y)
    yy,xx=np.indices(aperture.shape)
    central=(hull>0)&aperture&(abs(xx-cx)<width*.30)&(abs(yy-cy)<height*.44)
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY).astype('float32')
    # Compare with both flanks of the iris on the same row. A dark upper iris
    # gradient must not be measured as part of the pupil.
    flank=(hull>0)&aperture&(abs(xx-cx)>width*.29)&(abs(xx-cx)<width*.44)
    contrast=np.zeros_like(gray)
    for row in np.flatnonzero(central.any(axis=1)):
        left=gray[row,flank[row]&(xx[row]<cx)]
        right=gray[row,flank[row]&(xx[row]>cx)]
        if min(len(left),len(right))>=2:
            contrast[row]=min(np.median(left),np.median(right))-gray[row]
    dark=(contrast>=18)&central
    count,labels,stats,_=cv2.connectedComponentsWithStats(dark.astype('uint8'))
    if count<2:
        return None
    index=1+int(np.argmax(stats[1:,cv2.CC_STAT_AREA]))
    py,px=np.nonzero(labels==index)
    pupil_width,pupil_height=np.ptp(px)+1,np.ptp(py)+1
    if (len(px)<8 or min(pupil_width,pupil_height)<3 or pupil_width>.52*width
            or pupil_height>.74*height or pupil_height<.65*pupil_width):
        return None
    edge=central&~cv2.erode(central.astype('uint8'),np.ones((3,3),dtype='uint8')).astype(bool)
    if np.mean(edge[py,px])>.08:
        return None
    return {'center':[float(px.mean()),float(py.mean())],
            'width_height_px':[int(pupil_width),int(pupil_height)]}


def compare_eye(reference,rendered,expected,actual,limits=(.80,.05,.20)):
    union=int(np.count_nonzero(expected|actual))
    if not union or not expected.any() or not actual.any():
        return {'aperture':{'status':'not_measurable'},'pupil':{'status':'not_measurable'}}
    overlap=float(np.count_nonzero(expected&actual)/union)
    opening={'status':'difference' if overlap<limits[0] else 'within_review_threshold','iou':overlap,
             'reference_area_px':int(expected.sum()),'rendered_area_px':int(actual.sum())}
    source=pupil_features(reference,expected)
    candidate=pupil_features(rendered,actual)
    pupil={'status':'not_measurable','reference':source,'rendered':candidate}
    if source and candidate:
        shift=np.array(candidate['center'])-source['center']
        ratio=np.array(candidate['width_height_px'])/source['width_height_px']
        opening_width=np.ptp(np.nonzero(expected)[1])+1
        mismatch=np.linalg.norm(shift)>max(2.,limits[1]*opening_width) or np.max(abs(ratio-1))>limits[2]
        pupil.update(status='difference' if mismatch else 'within_review_threshold',center_error_xy_px=shift.tolist(),
                     width_height_ratio=ratio.tolist())
    return {'aperture':opening,'pupil':pupil}


def upper_contact(reference, rendered, source, actual, ellipse):
    """Compare the upper junction only where source iris meets the lid."""
    cx,cy,rx,ry=ellipse
    first=max(0,int(np.ceil(cx-.7*rx)))
    last=min(source.shape[1],int(np.floor(cx+.7*rx))+1)
    luminance=np.array([.2126,.7152,.0722])
    gap_columns=[]
    bright=0
    checked=0
    for x in range(first,last):
        source_rows=np.flatnonzero(source[:,x])
        actual_rows=np.flatnonzero(actual[:,x])
        if not len(source_rows) or not len(actual_rows):
            continue
        top=cy-ry*np.sqrt(1-((x-cx)/rx)**2)
        if top>source_rows[0]+1:
            continue
        # Exclude naturally visible white above the iris, e.g. a downward gaze.
        sy=int(source_rows[0])
        ay=int(actual_rows[0])
        if min(sy,ay)<4 or abs(ay-sy)>5:
            continue
        original=reference[sy-3:sy+2,x]@luminance
        if original.max()>=150:
            continue
        checked+=1
        band=rendered[ay-4:ay+2,x]@luminance
        count=int(np.count_nonzero(band>=150))
        if count:
            gap_columns.append(x)
            bright+=count
    return dict(checked_columns=checked,bright_pixels=bright,gap_columns=gap_columns)


def iris_projection(reference,rendered,source,actual,pupil):
    """Request bounded corrections only for repeatable errors in the render."""
    try:
        target=measure_iris(reference,source)
        observed=measure_iris(rendered,actual)
    except ValueError as error:
        return {'status':'not_measurable','reason':str(error)}
    delta=np.array(target['center_camera'])-observed['center_camera']
    radius_delta=np.array(target['radii_camera'])-observed['radii_camera']
    radii=np.array(observed['radii_camera'])
    # A lash seam can mimic a short iris. Require agreement of the pupil and
    # rim before translating the UV, and resolve the seam before resizing.
    shift=np.zeros(2)
    if 'center_error_xy_px' in pupil:
        pupil_delta=-np.array(pupil['center_error_xy_px'])
        reliable=(abs(delta)>1.5)&(delta*pupil_delta>0)&(abs(delta-pupil_delta)<1.5)
        shift[reliable]=np.clip(delta[reliable],-1.5,1.5)
    ratio=np.ones(2)
    adjust=abs(radius_delta)>np.maximum(2.,.08*radii)
    ratio[adjust]=np.clip(1+radius_delta[adjust]/radii[adjust],.94,1.06)
    return {'status':'measured','center_error_xy_px':(-delta).tolist(),
            'radius_error_xy_px':(-radius_delta).tolist(),'radii_px':radii.tolist(),
            'shift_px':shift.tolist(),'scale':ratio.tolist()}


def review_frontal_iris(front,regions,fit,preview,output=None,limits=(.80,.05,.20)):
    output=output or fit
    with np.load(ROOT/'cache/kk_neutral_template_v01/masks.npz') as template:
        labels,photo,registration=register(front,regions,dict(template))
    placements=json.loads((fit/'iris_placement.json').read_text(encoding='utf8'))
    projection=json.loads((fit/'fit_report.json').read_text(encoding='utf8'))['projection']
    with np.load(preview/'eye_apertures.npz') as apertures:
        x0,z0=apertures['origin']
        sx,sz=apertures['axis_scale']/projection['pixels_per_unit']
        cx,cy=projection['origin']
        world_z_origin=projection['z0']
        transform=np.array([[sx,0,x0-sx*cx],[0,-sz,z0+sz*world_z_origin*projection['pixels_per_unit']+sz*cy]])
        rendered=np.array(Image.open(preview/'neutral.png').convert('RGB'))
        dimensions=rendered.shape[1::-1]
        reference=cv2.warpAffine(photo,transform,dimensions,flags=cv2.INTER_LINEAR,borderValue=(255,255,255))
        expected=sorted(components(labels['eyes'],2,'eyes'),key=lambda mask:np.nonzero(mask)[1].mean())
        report={}
        overlay=rendered.copy()
        review_bounds=np.zeros(rendered.shape[:2],dtype=bool)
        for side,eye in zip('RL',expected):
            source=cv2.warpAffine(eye.astype('uint8'),transform,dimensions,flags=cv2.INTER_NEAREST).astype(bool)
            actual=apertures[side].astype(bool)
            report[side]=compare_eye(reference,rendered,source,actual,limits)
            report[side]['projection']=iris_projection(reference,rendered,source,actual,report[side]['pupil'])
            placement=placements['cf_Ohitomi_'+side+'02']
            center=np.asarray(registration['source_to_camera'])@np.r_[placement['center'],1]
            radii=np.asarray(placement['radii'])*registration['source_scale']*np.abs([sx,sz])
            ellipse=np.r_[transform@np.r_[center,1],radii]
            contact=upper_contact(reference,rendered,source,actual,ellipse)
            contact['camera_x']=[float((x+.5-transform[0,2])/sx) for x in contact['gap_columns']]
            contact['camera_per_pixel']=float(1/sx)
            report[side]['upper_contact']=contact
            review_bounds |= source|actual
            for mask,colour in ((source,(0,185,85)),(actual,(255,150,32))):
                contours,_=cv2.findContours(mask.astype('uint8'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
                cv2.drawContours(overlay,contours,-1,colour,1)
            for field,image,colour in (('reference',reference,(0,185,85)),('rendered',overlay,(255,150,32))):
                marker=report[side]['pupil'].get(field)
                if marker:
                    cv2.drawMarker(image,tuple(np.rint(marker['center']).astype(int)),colour,cv2.MARKER_CROSS,7,1)
    if review_bounds.any():
        y,x=np.nonzero(review_bounds)
        crop=np.s_[max(0,y.min()-20):y.max()+21,max(0,x.min()-18):x.max()+19]
        reference,overlay=reference[crop],overlay[crop]
    Image.fromarray(np.concatenate((reference,overlay),axis=1)).save(output/'iris_appearance_review.png')
    result={'eyes':report,'visual':'pending','overlay_colours':{'reference_eye_opening':'green','rendered_eye_opening':'orange'},
            'review_thresholds':{'aperture_iou_min':limits[0],'pupil_center_eye_width_fraction':limits[1],'pupil_center_floor_px':2,
                                 'pupil_width_height_relative_difference_max':limits[2]}}
    (output/'iris_appearance_review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    return result
