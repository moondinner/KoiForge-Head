"""Prepare registered diffuse skin; exclude independent eyes/brows/lashes and background."""
from pathlib import Path
import json,os
import cv2,numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt
from kk_front_guides import register
ROOT=Path(__file__).resolve().parents[1];REF=Path(os.environ.get('STB_KK_SKIN_REFERENCE_DIR',ROOT/'references/kk_head_fit/photo01_135005_v01'));OUT=Path(os.environ.get('STB_KK_SKIN_OUT',ROOT/'output/kk_photo01_skin_v03'));OUT.mkdir(exist_ok=True)
with np.load(ROOT/'cache/kk_neutral_template_v01/masks.npz') as d:masks,photo,reg=register(REF/'front.png',REF/'regions.png',dict(d))
surface=masks['skin']|masks['ears']
inside=cv2.erode(surface.astype('uint8'),np.ones((13,13),np.uint8)).astype(bool)
# Black marks outside the eye region can be moles, freckles or face paint.
# Limit lash inpainting by the eye openings, independently of the label colour.
_,eye_labels,eye_stats,_=cv2.connectedComponentsWithStats(masks['eyes'].astype('uint8'))
lash_zone=np.zeros_like(masks['eyes'])
for index,(_,_,width,_,_) in enumerate(eye_stats[1:],start=1):
    x_margin=max(3,round(.28*width))
    y_margin=max(3,round(.20*width))
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*x_margin+1,2*y_margin+1))
    lash_zone|=cv2.dilate((eye_labels==index).astype('uint8'),kernel)>0
eye_lashes=masks['lashes']&lash_zone
remove=cv2.dilate((masks['eyes']|masks['brows']|eye_lashes).astype('uint8'),np.ones((13,13),np.uint8)).astype(bool)&surface
clean=cv2.inpaint(photo,remove.astype('uint8')*255,9,cv2.INPAINT_TELEA)
# Extend interior skin, not the dark silhouette/white backdrop, over all unused pixels.
_,indices=distance_transform_edt(~inside,return_indices=True)
clean[~inside]=clean[indices[0][~inside],indices[1][~inside]]
Image.fromarray(clean).save(OUT/'skin_diffuse.png');Image.fromarray(remove.astype('uint8')*255).save(OUT/'removed_features.png')
colour=np.median(clean[320:450,550:700].reshape(-1,3),axis=0)/255
(OUT/'texture_config.json').write_text(json.dumps({'registration':reg,'side_srgb':colour.tolist(),'method':'reference projection with independent feature inpainting, interior boundary extension and side normal fade','source':str(REF/'front.png'),'side_depth':'inferred','source_shading':'retained','off_eye_black_pixels_excluded_from_lash_cleanup':int(np.count_nonzero(masks['lashes']&~lash_zone))},indent=2),encoding='utf8')
