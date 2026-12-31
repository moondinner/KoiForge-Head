"""Trace registered semantic brow/upper-lash artwork for native-UV baking."""
import argparse,json,os
from pathlib import Path
import cv2,numpy as np
from PIL import Image,ImageOps
from kk_neutral_template import ROOT,components
from kk_front_guides import register,PALETTE
from fit_kk_neutral import band

def smooth_alpha(source,transform,size):
    """Subpixel contour smoothing; retain acute lash tips instead of blurring them."""
    alpha=np.zeros(size[::-1],np.uint8)
    contours,_=cv2.findContours(source.astype('uint8'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        if cv2.contourArea(contour)<1:continue
        points=cv2.approxPolyDP(contour,.65,True)[:,0].astype('float32')
        for _ in range(3):
            previous=np.roll(points,1,axis=0);following=np.roll(points,-1,axis=0)
            a=previous-points;b=following-points
            cosine=(a*b).sum(1)/(np.linalg.norm(a,axis=1)*np.linalg.norm(b,axis=1)+1e-9)
            curve=[]
            for p,prev,nxt,sharp in zip(points,previous,following,cosine>.42):
                curve.extend([p,p] if sharp else [.75*p+.25*prev,.75*p+.25*nxt])
            points=np.asarray(curve,dtype='float32')
        mapped=cv2.transform(points[None],transform[:2])[0]
        cv2.fillPoly(alpha,[np.rint(mapped*256).astype('int32')],255,lineType=cv2.LINE_AA,shift=8)
    return alpha.astype('float32')/255
def main():
    p=argparse.ArgumentParser();p.add_argument('--front',type=Path,required=True);p.add_argument('--regions',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--include-lower',action='store_true');p.add_argument('--source-colour',action='store_true');p.add_argument('--allow-missing-lower',action='store_true');a=p.parse_args();a.out.mkdir(exist_ok=True)
    with np.load(ROOT/'cache/kk_neutral_template_v01/masks.npz') as d:target,photo,reg=register(a.front,a.regions,dict(d))
    labels=np.asarray(ImageOps.exif_transpose(Image.open(a.regions)).convert('RGB')).astype('float32')
    # Registration is measured on the front image, never on the label pixel grid.
    sx,sy=np.array(reg['source_size'])/np.array(labels.shape[1::-1])
    label_to_front=np.array([[sx,0,(sx-1)/2],[0,sy,(sy-1)/2],[0,0,1]])
    affine=np.vstack([reg['source_to_camera'],[0,0,1]])@label_to_front
    colours=np.array([list(bytes.fromhex(c[1:])) for c in PALETTE.values()],dtype='float32')
    dist=np.full(labels.shape[:2],np.inf);ids=np.zeros(labels.shape[:2],np.uint8)
    for i,c in enumerate(colours):
        delta=np.sum((labels-c)**2,axis=2);better=delta<dist;ids[better]=i;dist[better]=delta[better]
    names=list(PALETTE);artwork={}
    upper=np.zeros_like(target['lashes']);boxes=[]
    for eye in components(target['eyes'],2,'eyes'):
        x,top,bottom=band(eye);margin=round(np.ptp(x)*.3)
        yy,xx=np.indices(eye.shape);bound=np.interp(xx,x,(top+bottom)/2)
        roi=(xx>=x.min()-margin)&(xx<=x.max()+margin)&(yy>=top.min()-margin)&(yy<bound)
        upper|=target['lashes']&roi;boxes.append([int(x.min()),int(top.min()),int(x.max()),int(bottom.max())])
    # The mid-eye gate identifies upper components only. Keep each complete
    # component afterwards: the outer-corner hook extends below that gate.
    _,parts,stats,_=cv2.connectedComponentsWithStats(target['lashes'].astype('uint8'))
    upper_ids=[i for i in range(1,len(stats)) if np.count_nonzero(upper & (parts==i))>20]
    upper=np.isin(parts,upper_ids)
    lower=target['lashes'] & ~upper
    groups=[('upper',upper),('brows',target['brows'])]
    if a.include_lower:groups.append(('lower',lower))
    ai_sources={}
    if os.environ.get('STB_KK_AI_ART'):
        ai_dir=Path(os.environ['STB_KK_AI_ART'])
        for group,kind in [('upper','upper'),('brows','brow'),('lower','lower')]:
            sources=[np.asarray(Image.open(ai_dir/(side+'_'+kind+'.png')).convert('L'))>0 for side in ['image_left','image_right']]
            ai_sources[group]=np.logical_or(*sources).astype('float32')
        # AI masks use original front pixels, not the segmentation pixel grid.
        affine=np.vstack([reg['source_to_camera'],[0,0,1]])
        groups=[(name,cv2.warpAffine(src,affine[:2],photo.shape[1::-1],flags=cv2.INTER_NEAREST)>0) for name,src in ai_sources.items()]
    overlay=photo.copy()
    for name,mask in groups:
        if mask.sum()<10:
            if name=='lower' and ai_sources:
                Image.new('RGBA',(4,4),(0,0,0,0)).save(a.out/'lower_art.png')
                artwork['lower']={'origin_px':[0,0],'sample_scale':1,'size_px':[4,4],'image_size':[4,4],'observed_absent':True}
                continue
            if name=='lower' and a.allow_missing_lower:
                continue
            raise ValueError(name+' semantic artwork missing')
        yy,xx=np.nonzero(mask);origin=np.array([xx.min()-8,yy.min()-8]);size=np.array([np.ptp(xx)+17,np.ptp(yy)+17]);scale=3
        transform=np.array([[scale,0,(.5-origin[0])*scale-.5],[0,scale,(.5-origin[1])*scale-.5],[0,0,1]])@affine
        source=ai_sources[name] if ai_sources else np.isin(ids,[names.index('lashes')]+([names.index('brows')] if name=='brows' else [])).astype('float32')
        high_size=tuple(map(int,size*scale))
        alpha=smooth_alpha(source,transform,high_size)
        # Low-resolution masks select the feature only; expanded gates cannot
        # imprint their stair-stepped contour on the high-resolution artwork.
        near=cv2.dilate(mask.astype('uint8'),np.ones((9,9),np.uint8))
        gate=np.array([[scale,0,(.5-origin[0])*scale-.5],[0,scale,(.5-origin[1])*scale-.5]])
        alpha*=cv2.warpAffine(near,gate,high_size,flags=cv2.INTER_NEAREST)
        alpha=cv2.GaussianBlur(alpha,(0,0),.65)
        rgba=np.zeros((*alpha.shape,4),np.uint8)
        # Semantic mask supplies shape; original reference supplies dark ink colour.
        ink=photo[mask];lum=ink.max(1);colour=np.median(ink[lum<=np.percentile(lum,35)],axis=0).astype('uint8')
        rgba[:,:,:3]=colour;rgba[:,:,3]=np.rint(alpha*255).astype('uint8')
        if a.source_colour and name!='brows':
            # Shape still comes from the semantic map. Sample original artwork
            # for internal hair shading; extend dark source ink over edge pixels
            # so label/colour subpixel disagreement cannot create white fringes.
            from scipy.ndimage import distance_transform_edt
            core=mask & (photo.max(2)<205)
            if not core.any():raise ValueError(name+' reference ink missing')
            _,nearidx=distance_transform_edt(~core,return_indices=True)
            rgb=photo.copy();rgb[~core]=photo[nearidx[0][~core],nearidx[1][~core]]
            rgba[:,:,:3]=cv2.warpAffine(rgb,gate,high_size,flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)
        artwork[name]={'origin_px':origin.tolist(),'sample_scale':scale,'size_px':size.tolist(),'image_size':list(high_size)}
        Image.fromarray(rgba).save(a.out/(name+'_art.png'))
        contours,_=cv2.findContours(mask.astype('uint8'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(overlay,contours,-1,(0,190,150),1)
    Image.fromarray(overlay).save(a.out/'feature_overlay.jpg')
    (a.out/'art.json').write_text(json.dumps({'method':('AI source-bound polygons -> 3x antialiased artwork -> native UV' if ai_sources else 'complete semantic components including hooks -> 3x antialiased artwork -> native UV'),'source_label_size':list(labels.shape[1::-1]),'artwork':artwork,'registration':reg,'eyes':boxes,'upper_components':len(upper_ids),'lower_semantic_pixels':int(ai_sources['lower'].sum()) if ai_sources else int(lower.sum()),'scope':'brows, full upper and reference lower lashes' if a.include_lower else 'brows and full upper lashes; lower lashes retained','source_colour':a.source_colour,'visual':'pending'},indent=2),encoding='utf8')
if __name__=='__main__':main()
