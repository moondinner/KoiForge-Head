from pathlib import Path
import sys,json,numpy as np
from PIL import Image
def extract(ref,mask_path):
 mask=np.array(Image.open(mask_path).convert('RGB'),np.int32)
 img=np.array(Image.open(ref).convert('RGB'))
 if img.shape!=mask.shape:raise ValueError("头像和分区图尺寸不同")
 def area(col):return ((mask-col)**2).sum(2)<55**2
 y,x=np.where(area([0,255,255]))
 if len(x)<20 or np.ptp(x)<16:raise ValueError("分区图缺少有效的眼部标记")
 span=x.max()-x.min()
 cx=x.mean();cy=y.mean()
 yy,xx=np.indices(mask.shape[:2])
 u=abs(xx-cx)/span;v=(yy-cy)/span
 # Paired lower cheek patches, avoiding eyes, lips, hair and outline.
 ok=area([255,128,160])&(u>.115)&(u<.225)&(v>.34)&(v<.435)
 px=img[ok].astype(float)
 if len(px)<=300:raise ValueError("可见下脸区域过小，无法校准")
 mid=np.median(px,axis=0)
 valid=np.max(abs(px-mid),axis=1)<16
 if valid.sum()<100:raise ValueError("未找到稳定的肤色样本")
 tone=np.median(px[valid],axis=0)
 # Skin near side of lower cheek. Exclude high-chroma ink and hair.
 sel=area([255,128,160])&(u>.27)&(u<.50)&(v>.20)&(v<.39)&(np.max(abs(img.astype(float)-tone),axis=2)<42)
 edge=img[sel]
 if len(edge)<=200:raise ValueError("侧脸取样不足，无法估计辅助色")
 shade=np.percentile(edge,15,axis=0)
 blush=area([255,128,160])&(u>.26)&(u<.39)&(v>.155)&(v<.25)
 cheek=img[blush]
 if len(cheek)<80: raise ValueError("参考图缺少可见脸颊")
 strength=float(np.clip(np.median(tone[1:]-np.median(cheek,axis=0)[1:])/75,.08,.52))
 return dict(rgb=tone.round().astype(int).tolist(),side=shade.round().astype(int).tolist(),pixels=int(valid.sum()),blush=strength,cx=cx,cy=cy,width=int(span),ref=str(ref))
