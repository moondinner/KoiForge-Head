from pathlib import Path
import numpy as np,json,cv2
from PIL import Image
import sys
d=Path(sys.argv[-1])
f=d/'input.json'
cfg=json.loads(f.read_bytes());fit=Path(cfg['fit']);rep=json.loads(fit.read_bytes())
mask=Image.open(fit.parent.parent/'preflight/regions_prepared.png').convert('RGB')
w,h=rep['registration']['source_size'];r=min(1.,1600/max(w,h))
rgb=np.array(mask.resize((round(w*r),round(h*r)),Image.Resampling.NEAREST),np.float32)
dist=np.full(rgb.shape[:2],1e9,np.float32);idx=np.zeros_like(dist,dtype='uint8')
for i,c in enumerate(['ffffff','ff80a0','ffff00','00ffff','00ff00','000000','0000ff','ff0000']):
 delta=((rgb-np.array(list(bytes.fromhex(c)),np.float32))**2).sum(2)
 idx[delta<dist]=i;np.minimum(dist,delta,out=dist)
aff=np.array(rep['registration']['source_to_camera'])
aff=aff@np.linalg.inv([[r,0,(r-1)/2],[0,r,(r-1)/2],[0,0,1]])
labels=cv2.warpAffine(idx,aff,(1254,1254),flags=cv2.INTER_NEAREST)
def parts(k):
 _,lab,stats,_=cv2.connectedComponentsWithStats((labels==k).astype('uint8'))
 return [lab==i for i in sorted(range(1,len(stats)),key=lambda i:-stats[i,4])[:2]]
def pixels(m):
 y,x=np.where(m)
 return abs(x-630)*kpx,(y-710.55)*kpx+204
kpx=(1008/.216)/3650
eyes=parts(3);brows=parts(4)
def desc(m):
 x,y=pixels(m);return np.round([min(x),max(x),min(y),max(y)]).astype(int).tolist()
print(d.name,'eye',list(map(desc,eyes)),'brow',list(map(desc,brows)))

photo=np.array(Image.open(cfg['ref']).convert('RGB'))
def color(m):
 c=np.median(photo[m],axis=0)/255
 return np.round(np.maximum(.008,c**2.2),4).tolist()+[1.]
def browfit(m):
 x,y=pixels(m);l,h=np.percentile(x,[.25,99.75]);span=h-l
 t=(x-l)/span
 coef=np.polyfit(t,y,2)
 thick=np.clip(np.percentile(abs(y-np.polyval(coef,t)),94),3.,14.)
 return [l,h,*coef,thick]
brow=np.mean([browfit(m) for m in brows],axis=0)
cen=np.mean([np.mean(pixels(m)[0]) for m in eyes])
width=np.mean([np.ptp(pixels(m)[0]) for m in eyes])
def profile(k):
 alpha=np.asarray(Image.open(d/(k+'.png')))[:,:,3]
 spans=[]
 for a in np.arange(round(cen-width*.42),round(cen+width*.42)):
  for side in [-1,1]:
   ix=np.flatnonzero(alpha[:,504+side*a]>100)
   if not len(ix):continue
   u=max(np.split(ix,np.where(np.diff(ix)>1)[0]+1),key=len)
   if len(u)>5:spans.append([(a-cen)/width,u.min(),u.max()])
 t,top,bot=np.array(spans).T
 def fit(y):
  p=np.polyfit(t,y,2)
  for _ in range(3):
   ok=abs(y-np.polyval(p,t))<max(6,width*.046)
   p=np.polyfit(t[ok],y[ok],2)
  return p
 return fit(top),fit(bot)
lines={k:np.array(profile(k)).round(3).tolist() for k in ['up','mid','down']}
print('profile',np.round(brow,1),[np.round(lines[k][0],1) for k in lines])
target=[]
for a in np.linspace(-.32,.32,17):
 each=[]
 for m in eyes:
  x,y=pixels(m);yi=y[abs(x-cen-width*a)<2.5]
  if len(yi):each.append([yi.min(),yi.max()])
 assert each
 target.append(np.mean(each,axis=0).tolist())
data=dict(brow=brow.tolist(),pigment=color(brows[0]|brows[1]),center=cen,width=width,lines=lines,target=target)
(d/'fit.json').write_text(json.dumps(data))
