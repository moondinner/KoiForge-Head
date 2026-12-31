from pathlib import Path
import argparse,json,hashlib
import cv2,numpy as np
from PIL import Image,ImageOps
from kk_front_guides import PALETTE,NAMES,components,contours,center,read_pair

def exclude_thin_outline_tails(ids):
    """Remove unfilled neck/clothing ink attached to an otherwise complete face."""
    skin=(ids==NAMES.index('skin')).astype('uint8')
    core=cv2.morphologyEx(skin,cv2.MORPH_OPEN,np.ones((5,5),np.uint8))
    if not core.any():return ids,None
    body=components(core.astype(bool),1,'脸部实色')[0]
    if body[[0,-1]].any() or body[:,[0,-1]].any():return ids,None
    outline=max(contours(body),key=cv2.contourArea)
    for feature,count in [('eyes',2),('mouth',1)]:
        if not all(cv2.pointPolygonTest(outline,tuple(center(m)),False)>=0 for m in components(ids==NAMES.index(feature),count,feature)):return ids,None
    filled=np.zeros_like(skin);cv2.drawContours(filled,[outline],-1,1,cv2.FILLED)
    keep=cv2.dilate(filled,np.ones((3,3),np.uint8)).astype(bool)
    keep|=ids==NAMES.index('ears')
    removed=(ids!=0)&~keep
    # Ignore the ordinary antialiased halo immediately next to a clean head.
    distance=cv2.distanceTransform((~keep).astype('uint8'),cv2.DIST_L2,5)
    if not removed.any() or float(distance[removed].max())<.02*ids.shape[1]:return ids,None
    # This cleanup only handles thin line residue, never a filled missing head.
    if not removed.any() or cv2.erode(removed.astype('uint8'),np.ones((5,5),np.uint8)).any():return ids,None
    result=ids.copy();result[removed]=0
    return result,{'method':'thin_unfilled_outline_tails','removed_pixels':int(removed.sum()),'working_size':[ids.shape[1],ids.shape[0]]}



def complete_semantic_eye_openings(ids):
    """Merge enclosed white sclera islands touching cyan; never use photo pixels."""
    eye=NAMES.index('eyes')
    result=ids.copy()
    n,labels,stats,_=cv2.connectedComponentsWithStats((ids==0).astype('uint8'))
    added=0
    for i in range(1,n):
        x,y,w,h,area=stats[i]
        if area<max(32,ids.size*.00002):continue
        if x==0 or y==0 or x+w==ids.shape[1] or y+h==ids.shape[0]:continue
        part=labels==i
        rim=cv2.dilate(part.astype('uint8'),np.ones((3,3),np.uint8)).astype(bool)&~part
        if not (rim&(ids==eye)).any():continue
        # An eye-white region must be bounded by an eye, skin or lashes.
        # A stray antialiased pixel can quantize to another palette label.
        if np.mean(np.isin(ids[rim],[0,eye,NAMES.index('skin'),NAMES.index('lashes')]))<.99:continue
        result[part]=eye;added+=int(area)
    return result,{'method':'enclosed_semantic_sclera_union','added_pixels':added}


def prepare(front,regions,out):
    front=Path(front);regions=Path(regions);out=Path(out);out.mkdir(exist_ok=True,parents=True)
    rgb=np.asarray(ImageOps.exif_transpose(Image.open(regions)).convert('RGB'));colors=np.array([list(bytes.fromhex(c[1:])) for c in PALETTE.values()]);dist=np.full(rgb.shape[:2],np.inf);ids=np.zeros(rgb.shape[:2],np.uint8)
    for i,color in enumerate(colors):
        d=np.sum((rgb.astype(float)-color)**2,axis=2);take=d<dist;ids[take]=i;dist[take]=d[take]
    clean,report=exclude_thin_outline_tails(ids)
    result=rgb.copy();result[(ids!=0)&(clean==0)]=255
    complete,eye_report=complete_semantic_eye_openings(clean)
    result[(clean==0)&(complete==NAMES.index('eyes'))]=colors[NAMES.index('eyes')]
    path=out/'regions_prepared.png';Image.fromarray(result).save(path)
    # Original strict registration validator remains authoritative.
    read_pair(front,path)
    record={'source_front_sha256':hashlib.sha256(front.read_bytes()).hexdigest(),'source_regions_sha256':hashlib.sha256(regions.read_bytes()).hexdigest(),'cleanup':report,'eye_opening_completion':eye_report,'output_regions':str(path.resolve()),'head_clipping_guard_retained':True,'unmodified_retained_pixels_exact':bool(np.array_equal(result[clean!=0],rgb[clean!=0]))}
    (out/'input_preflight.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8');return record
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--front',required=True);p.add_argument('--regions',required=True);p.add_argument('--out',required=True);a=p.parse_args();print(json.dumps(prepare(a.front,a.regions,a.out),ensure_ascii=False))
