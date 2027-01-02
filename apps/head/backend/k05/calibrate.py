from feedback import *
def calibrate(n):
 base=arr('FFE7DF');aux=arr('FFAF92')
 target=np.array(refs[n]['rgb'],float);shadow=np.array(refs[n]['side'],float)
 if not (t/(n+'_main_side.png')).exists():
  for k,a,b in [('base',base,aux),('sub',base,arr('925B47')),('main',arr('EEDBCE'),aux)]:render(n,k,a,b)
 probes=[images(n,k) for k in ['base','sub','main']]
 # Primary fit uses paired cheek regions. Side and neck are held out for verification.
 def mainobs(img):return read(img)[:2].mean(0)
 def score(img):
  c=read(img)
  return float(np.mean((c[:2]-target)**2))
 a,b,c=probes
 slope=np.clip((mainobs(a)-mainobs(c))/(base-arr('EEDBCE')),0.65,3)
 primary=base+(target-mainobs(a))/slope
 primary=np.rint(primary.clip(0,255))
 aux0=aux+primary-base
 history=[]
 def attempt(k,p,q):
  p=np.rint(p.clip(0,255));q=np.rint(q.clip(0,255))
  pic=render(n,k,p,q)
  history.append(dict(label=k,main=code(p),sub=code(q),rgb=read(pic).tolist(),score=score(pic)))
  print(n,k,code(p),code(q),mainobs(pic),score(pic),flush=True)
  return pic
 best=(999,None)
 for j in range(6):
  pic=attempt('solve'+str(j),primary,aux0)
  if score(pic)<best[0]:best=score(pic),primary.copy()
  err=target-mainobs(pic)
  if max(abs(err))<=1:break
  step=np.sign(err)*np.maximum(np.rint(abs(err)/slope),1)*(abs(err)>.6)
  nxt=(primary+step).clip(0,255)
  if np.array_equal(nxt,primary):break
  primary=nxt
 primary=best[1]
 for j in [-1,1]:
  attempt('fine'+str(j),primary+j,aux0)
 # Select the best measured level independently for each RGB channel.
 primary=np.array([arr(min(history,key=lambda h:abs(np.mean(np.array(h['rgb'])[:2,i])-target[i]))['main'])[i] for i in range(3)])
 return n,base,aux,target,shadow,probes,primary,history,attempt


def solve(n):
 n,base,aux,target,shadow,probes,primary,history,attempt=calibrate(n)
 # Measure only ear-side shading pixels that respond to secondary color.
 h,w=probes[0][1].shape[:2];y,x=np.indices((h,w))
 a=probes[0][1].astype(float);b=probes[1][1].astype(float)
 sel=(x>142)&(x<237)&(y>345)&(y<445)&(a[:,:,1]>144)&(a[:,:,2]>114)&(a[:,:,0]>215)&((a-b).mean(2)>6)&((a-b).mean(2)<32)
 assert sel.sum()>50
 def shadowobs(img):return np.percentile(img[1][sel],75,axis=0)
 def choose(p):
  options=[]
  # Blend between the KK native secondary and the reference-derived side tone.
  for i,u in enumerate([0,.33,.66,1]):
   q=np.minimum(p,np.rint((aux+p-base)*(1-u)+shadow*u))
   img=attempt('shadow'+str(i),p,q)
   rgb=shadowobs(img)
   val=np.mean(np.square(rgb-shadow))
   options.append((val,q));history[-1].update(side=rgb.tolist(),sideMse=val)
  # Invert measured secondary gain around the best observed level.
  q=min(options,key=lambda a:a[0])[1]
  for j in range(3):
   ref=min(options,key=lambda a:a[0])
   rgb=next(np.array(h['side']) for h in history if 'side' in h and h['sub']==code(ref[1]))
   q=np.clip(ref[1]+np.rint((shadow-rgb)*2.7),0,255)
   if any(code(a)==code(q) for _,a in options):break
   img=attempt('shade'+str(j),p,q)
   rgb=shadowobs(img)
   val=np.mean(np.square(rgb-shadow))
   options.append((val,q));history[-1].update(side=rgb.tolist(),sideMse=val)
  return min(options,key=lambda a:a[0])[1]
 # Avoid the red saturation plateau.
 for j in range(3):
  red=primary.copy();red[0]=max(0,red[0]-4*(j+1))
  img=attempt('red'+str(j),red,aux+primary-base)
  if read(img)[0,0]<target[0]-2:break
 primary[0]=arr(min(history,key=lambda h:abs(np.mean(np.array(h['rgb'])[:2,0])-target[0]))['main'])[0]
 sub=choose(primary)
 def loss(a):
  return np.mean((read(a)[:2]-target)**2)
 img=attempt('validate',primary,sub)
 for i in range(2):
  err=target-read(img)[:2].mean(0)
  if np.max(abs(err))<=1:break
  p=np.clip(primary+np.sign(err)*(abs(err)>.6),0,255)
  test=attempt('polish'+str(i),p,sub)
  if loss(test)<loss(img):primary=p;img=test
  else:break
 out=render(n,'final',primary,sub,True)
 print('final',n,code(primary),code(sub),read(out),flush=True)
 data=dict(name=n,main=code(primary),sub=code(sub),target=target.tolist(),sideTarget=shadow.tolist(),maskPixels=int(sel.sum()),original=read(probes[0]).tolist(),actual=read(out).tolist(),sideBefore=shadowobs(probes[0]).tolist(),sideAfter=shadowobs(out).tolist(),trials=history)
 (d/(n+'.json')).write_text(json.dumps(data,indent=2),'utf8')
if __name__=='__main__':
 import shutil
 dest=d/'delivery'/'UserData/chara/female'
 dest.mkdir(parents=True,exist_ok=True)
 try:
  for n in refs:
   solve(n)
   card=t/(n+'_final_card.png')
   assert ('koiforge.k05.palette.'+n).encode() in card.read_bytes()
   Image.open(card).verify()
   status=(t/'status.txt').read_text('utf8')
   row=next(line.split(' CARD ')[1].split() for line in status.splitlines() if ' CARD '+n+' saved ' in line)
   meta=json.loads((d/(n+'.json')).read_bytes())
   assert row[2]==row[3].split('=')[1] and row[4]==meta['main']+'/'+meta['sub']
   shutil.copyfile(card,dest/('K05_'+n+'.png'))
 finally:send('end')
