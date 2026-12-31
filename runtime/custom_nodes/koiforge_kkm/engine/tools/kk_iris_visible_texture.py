"""Keep original visible iris pixels; generated texture supplies unseen regions only."""
from pathlib import Path
import cv2,numpy as np
from PIL import Image
from kk_neutral_template import components
from kk_iris_measure import iris_colour_region

def sample_unseen_iris(generated, x_in_camera, y_in_camera, radii):
    """Place artwork in camera units with equal magnification in both directions."""
    rgb = np.asarray(Image.open(generated).convert('RGB'))
    # The independent iris image has a light background. Retain its complete silhouette,
    # including enclosed highlights, when establishing a single scale for its artwork.
    count, _, stats, _ = cv2.connectedComponentsWithStats((rgb.min(axis=2)<190).astype('uint8'))
    if count < 2:
        raise ValueError('独立虹膜图缺少可识别的轮廓')
    x, y, w, h, _ = stats[1+np.argmax(stats[1:,cv2.CC_STAT_AREA])]
    if min(w,h) < 8:
        raise ValueError('独立虹膜图有效轮廓太小')
    center = np.array([x+(w-1)/2,y+(h-1)/2])
    source_radii = np.array([(w-1)/2,(h-1)/2])
    magnification = float(np.min(np.array(radii)/source_radii))
    dx = x_in_camera/magnification
    dy = y_in_camera/magnification
    # Where the target ellipse extends past the artwork, continue the nearest radial
    # colour at its rim. This leaves the pupil and highlights at their source proportions.
    distance = np.hypot(dx/source_radii[0],dy/source_radii[1])
    # Take extension colours just inside the dark limbal rim so a narrow border
    # does not become a thick band when the destination is much taller.
    inset = np.minimum(1.,.91/np.maximum(distance,1e-6))
    image = cv2.remap(rgb,(center[0]+dx*inset).astype('float32'),
                      (center[1]+dy*inset).astype('float32'),cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    return image, {'source_extent_px':[int(w),int(h)],'camera_pixels_per_artwork_pixel':magnification,
                   'aspect_preserved':True,'outside_source_rim':'radial edge colour'}

def preserve_visible(photo,eye_masks,placements,registration,generated,out,artwork_by_eye=None):
    out=Path(out);out.mkdir(exist_ok=True)
    if artwork_by_eye:
        w=h=512
    else:
        with Image.open(generated) as image:
            w,h=image.size
    yy,xx=np.indices((h,w),dtype='float32');reports={}
    M=np.array(registration['source_to_camera']);scale=registration['source_scale']
    eyes=sorted(components(eye_masks,2,'eyes'),key=lambda eye:np.nonzero(eye)[1].mean())
    for name,eye in zip(['cf_Ohitomi_R02','cf_Ohitomi_L02'],eyes):
        iris_colour_region(photo,eye)
        center=M@np.r_[placements[name]['center'],1];rx,ry=np.array(placements[name]['radii'])*scale
        # Use the validated full ellipse to bound the visible source pixels.
        # Brown lash/iris connectivity and low-saturation highlights must not
        # shrink the retained region down to a small coloured highlight patch.
        py,px=np.indices(eye.shape)
        visible=eye & (((px-center[0])/rx)**2+((py-center[1])/ry)**2<=1)
        dx=((xx+.5)/w-.5)*rx/.4;dy=((yy+.5)/h-.5)*ry/.4
        base,artwork=sample_unseen_iris(artwork_by_eye[name] if artwork_by_eye else generated,dx,dy,(rx,ry))
        mapx=(center[0]+dx).astype('float32');mapy=(center[1]+dy).astype('float32')
        source=cv2.remap(photo,mapx,mapy,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE).astype('float32')
        alpha=visible.astype('float32')
        if artwork_by_eye:
            opacity=cv2.remap(alpha,mapx,mapy,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)
            method='original visible iris including enclosed highlights; generated artwork only outside visible mask'
        else:
            opacity=cv2.remap(cv2.GaussianBlur(alpha,(0,0),.65),mapx,mapy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            method='original visible iris including enclosed highlights; .65 camera pixel edge blend'
        opacity*=(((xx+.5)/w-.5)**2+((yy+.5)/h-.5)**2<=.402**2)
        result=np.rint(source*opacity[:,:,None]+base*(1-opacity[:,:,None])).clip(0,255).astype('uint8')
        Image.fromarray(result).save(out/(name+'.png'))
        core=opacity>.999
        error=float(np.max(np.abs(result.astype('float32')[core]-source.clip(0,255)[core]))) if core.any() else None
        if error is None or error>.501:raise ValueError('原图虹膜可见区域保留检查失败')
        reports[name]={'source_core_max_rounding_error_255':error,'source_covered_texture_fraction':float(np.mean(opacity>.5)),
                       'unseen_artwork':artwork,'method':method}
    return reports
