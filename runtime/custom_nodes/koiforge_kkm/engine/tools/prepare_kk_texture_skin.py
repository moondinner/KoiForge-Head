"""Reuse historical skin preparation in the explicit modeling camera.

AI feature masks also clean the skin projection, preventing duplicate lashes.
"""
import os,json,runpy
from pathlib import Path
import cv2,numpy as np
from PIL import Image
import kk_front_guides

original=kk_front_guides.register
fit=json.loads((Path(os.environ['STB_KK_FIT_DIR'])/'fit_report.json').read_text(encoding='utf8'))

def brow_cleanup_mask(brows):
    # Fine tapered ends can extend beyond the semantic brow. Expand along
    # the brow while keeping the vertical margin small in camera pixels.
    count,labels,stats,_=cv2.connectedComponentsWithStats(brows.astype('uint8'))
    expanded=brows.copy()
    for index in range(1,count):
        width=int(stats[index,cv2.CC_STAT_WIDTH])
        horizontal=max(3,round(width*.30))
        vertical=max(2,round(width*.07))
        kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*horizontal+1,2*vertical+1))
        expanded|=cv2.dilate((labels==index).astype('uint8'),kernel)>0
    return expanded

def aligned(front,regions,native):
    masks,photo,reg=original(front,regions,native);expected=fit['registration']
    assert reg['source_size']==expected['source_size']
    transform=(np.vstack([expected['source_to_camera'],[0,0,1]])@np.linalg.inv(np.vstack([reg['source_to_camera'],[0,0,1]])))[:2]
    size=photo.shape[1::-1]
    photo=cv2.warpAffine(photo,transform,size,flags=cv2.INTER_CUBIC,borderValue=(255,255,255))
    masks={k:cv2.warpAffine(v.astype('uint8'),transform,size,flags=cv2.INTER_NEAREST)>0 for k,v in masks.items()}
    if os.environ.get('STB_KK_AI_ART'):
        folder=Path(os.environ['STB_KK_AI_ART']);affine=np.array(expected['source_to_camera'])
        for kind,target in [('brow','brows'),('upper','lashes'),('lower','lashes')]:
            for side in ['image_left','image_right']:
                mask=np.asarray(Image.open(folder/(side+'_'+kind+'.png')).convert('L'))>0
                masks[target]|=cv2.warpAffine(mask.astype('uint8'),affine,size,flags=cv2.INTER_NEAREST)>0
    masks['brows']=brow_cleanup_mask(masks['brows'])
    return masks,photo,expected
kk_front_guides.register=aligned
runpy.run_path(str(Path(__file__).with_name('prepare_photo01_skin_v03.py')),run_name='__main__')
