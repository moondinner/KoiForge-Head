from pathlib import Path
from PIL import Image
import sys,json,time,numpy as np
d=Path(sys.argv[1]);t=d/'trial'
refs={n:json.loads((d/('report_'+n+'.json')).read_bytes())['profile'] for n in json.loads((d/'jobs.json').read_bytes())}
def code(a):return ''.join('%02X'%int(v) for v in np.clip(np.rint(a),0,255))
def arr(hex):return np.array(list(bytes.fromhex(hex)),float)
def send(msg):
 seq=len(list(t.glob('req*.txt')))
 tmp=t/'send.tmp';tmp.write_text(msg,'ascii');tmp.rename(t/f'req{seq}.txt')
 return seq
def wait(seq):
 for _ in range(3800):
  p=t/f'done{seq}.txt'
  try:
   if p.exists() and p.stat().st_size>10:return p.read_text('utf8')
   if (t/'status.txt').exists() and ' ERROR ' in (t/'status.txt').read_text('utf8'):raise RuntimeError('KK log')
  except PermissionError:pass
  time.sleep(.25)
 raise TimeoutError()
def render(role,label,main,sub,save=False):
 msg=f"{role} {label} {code(main)} {code(sub)} "+('save' if save else 'test')
 seq=send(msg)
 actual=wait(seq)
 assert actual.strip()==msg.split(' ',2)[-1].rsplit(' ',1)[0],(actual,msg)
 return images(role,label)
def images(role,tag):
 return [np.array(Image.open(t/(role+'_'+tag+k+'.png')).convert('RGB')) for k in ('','_side')]
def median(a,rect):
 x,y,X,Y=rect
 return np.median(a[y:Y,x:X],axis=(0,1))
def read(imgs):
 a,b=imgs
 return np.array([median(a,(332,509,352,533)),median(a,(448,509,468,533)),median(a,(378,620,420,628)),median(b,(377,507,415,529)),median(b,(340,596,377,608)),median(a,(367,156,433,185))])
