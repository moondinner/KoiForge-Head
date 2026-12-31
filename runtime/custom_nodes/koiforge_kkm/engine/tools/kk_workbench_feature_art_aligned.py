"""Use the actual fit camera for reference artwork; retain the archived tracer."""
import json,os
from pathlib import Path
import cv2,numpy as np
import kk_workbench_feature_art as art
original=art.register
fit=json.loads((Path(os.environ['STB_KK_FIT_DIR'])/'fit_report.json').read_text(encoding='utf8'))
def aligned(front,regions,native):
 masks,photo,reg=original(front,regions,native)
 expected=fit['registration'];assert reg['source_size']==expected['source_size']
 transform=(np.vstack([expected['source_to_camera'],[0,0,1]])@np.linalg.inv(np.vstack([reg['source_to_camera'],[0,0,1]])))[:2]
 size=photo.shape[1],photo.shape[0]
 masks={k:cv2.warpAffine(v.astype('uint8'),transform,size,flags=cv2.INTER_NEAREST).astype(bool) for k,v in masks.items()}
 photo=cv2.warpAffine(photo,transform,size,flags=cv2.INTER_CUBIC,borderValue=(255,255,255))
 return masks,photo,expected
art.register=aligned
art.main()
