"""Separate face and ear sampling domains; prevent ears projecting onto cheeks."""
import os,json
from pathlib import Path
import cv2,numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt
from kk_front_guides import register
ROOT=Path(__file__).resolve().parents[1];FIT=Path(os.environ['STB_KK_FIT_DIR']);OUT=Path(os.environ['STB_KK_SKIN_OUT']);REF=Path(os.environ['STB_KK_SKIN_REFERENCE_DIR'])
with np.load(ROOT/'cache/kk_neutral_template_v01/masks.npz') as n:masks,photo,reg=register(REF/'front.png',REF/'regions.png',dict(n))
expected=json.loads((FIT/'fit_report.json').read_text())['registration']
t=(np.vstack([expected['source_to_camera'],[0,0,1]])@np.linalg.inv(np.vstack([reg['source_to_camera'],[0,0,1]])))[:2]
source=np.array(Image.open(OUT/'skin_diffuse.png').convert('RGB'));report={}
for name,kind in [('face','skin'),('ear','ears')]:
    mask=cv2.warpAffine(masks[kind].astype('uint8'),t,source.shape[1::-1],flags=cv2.INTER_NEAREST)
    inside=cv2.erode(mask,np.ones((61 if name=='face' else 7,)*2,np.uint8))>0
    if not inside.any():raise ValueError('Missing source texture domain: '+name)
    _,idx=distance_transform_edt(~inside,return_indices=True);rgb=source.copy();rgb[~inside]=source[idx[0][~inside],idx[1][~inside]]
    Image.fromarray(rgb).save(OUT/(name+'_diffuse.png'));report[name]={'source_pixels':int(inside.sum()),'method':'semantic interior extension; separate sampling domain','erosion_kernel':61 if name=='face' else 7,'camera_canvas':list(source.shape[1::-1])}
(OUT/'texture_domains.json').write_text(json.dumps(report,indent=2),'utf8')
