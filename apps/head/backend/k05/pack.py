from pathlib import Path
import sys,json,zipfile,hashlib
import numpy as np,UnityPy
sys.path.insert(0,str(Path(__file__).resolve().parent/'tools'))
import kk_native_head_contract as contract
root=Path(sys.argv[2])
n=sys.argv[1]
w=root/n
mat=np.array(json.loads((w/'geo_a/export_policy.json').read_bytes())['matrix'])
curves=json.loads((w/'curves.json').read_bytes())
cover=json.loads((w/'cover.json').read_bytes())
slug='kf05_'+n+'_a'
with zipfile.ZipFile(w/'tone_a.zipmod') as z:files={k:z.read(k) for k in z.namelist()}
key=next(k for k in files if k.endswith('.unity3d'))
env=UnityPy.load(files[key])
check={}
for obj in env.objects:
 if obj.type.name!='Mesh':continue
 name=obj.peek_name()
 if name not in set(curves)|set(cover)|{'cf_O_noseline'}:continue
 mesh=obj.read_typetree()
 base=contract.positions(mesh);tri=contract.triangles(mesh)
 normal=contract.normals(base,tri)
 arrays=contract.shape_arrays(mesh)
 keyname=next(k for k in arrays if k.startswith('eye_') and k.endswith('00_def_cl'))
 op=arrays[keyname[:-2]+'op'];cl=arrays[keyname]
 correction=np.array(cover[name])@mat if name in cover else np.zeros_like(op)
 s=mesh['m_Shapes']
 old=s['vertices'];frames=s['shapes']
 ch=s['channels'];s['vertices']=[];s['shapes']=[];s['fullWeights']=[]
 knots={0.,1.}
 if name in curves:knots.add(curves[name]['peak'])
 if name in cover:knots.add(.80)
 def target(t):
  # Native open and close channels sum to 100. Preserve the open endpoint at 80/20.
  v=(.2*(1-t))*op+t*cl+max(0.,(t-.80)/.20)*correction
  if name in curves:
   peak=curves[name]['peak']
   v+=max(0,min(t/peak,(1-t)/(1-peak)))*(np.array(curves[name]['delta'])@mat)
  return v
 def vec(x):return dict(zip('xyz',map(float,x)))
 expected=[]
 for c in ch:
  f=frames[c['frameIndex']]
  c['frameIndex']=len(s['shapes'])
  if c['name']!=keyname:
   v=old[f['firstVertex']:f['firstVertex']+f['vertexCount']]
   s['shapes'].append(dict(f,firstVertex=len(s['vertices'])));s['vertices'].extend(v);s['fullWeights'].append(100.)
   continue
  c['frameCount']=len(knots)
  for t in sorted(knots):
   v=target(t)
   assert np.isfinite(v).all()
   norm=contract.normals(base+v,tri)-normal
   s['shapes'].append(dict(f,firstVertex=len(s['vertices']),vertexCount=len(v),hasNormals=True,hasTangents=False))
   for j,a in enumerate(v):
    s['vertices'].append(dict(index=j,vertex=vec(a),normal=vec(norm[j]),tangent=dict.fromkeys('xyz',0.)))
   s['fullWeights'].append(20.+80.*t)
   expected.append((20.+80.*t,v))
 check[name]=keyname,expected
 obj.save_typetree(mesh)
bundle,=env.files.values()
stream,=bundle.files.values()
bundle.files={'CAB-'+hashlib.sha256((slug+'c').encode()).hexdigest()[:32]:stream}
files[key]=bundle.save(packer='lz4')
files['manifest.xml']=files['manifest.xml'].replace(b'0.5.0',b'0.5.2')
out=root/'delivery'/('K05_'+n+'.zipmod')
with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED) as z:
 for path,data in files.items():z.writestr(path,data)
with zipfile.ZipFile(out) as z:
 assert z.testzip() is None
 e=UnityPy.load(z.read(key))
 old=contract.meshes(UnityPy.load(str(w/('geo_a/'+slug+'.unity3d'))))
 new=contract.meshes(e)
 names=json.loads((w/'geo_a/export_policy.json').read_bytes())['authored']
 count=0;report={}
 for name in names:
  source=old[name][1]
  actual=new.get(name,new.get(slug+'_'+name))[1]
  assert np.allclose(contract.positions(source),contract.positions(actual),atol=1e-7)
  a,b=source['m_Shapes'],actual['m_Shapes']
  assert len(a['channels'])==len(b['channels'])
  at=0
  for x,y in zip(a['channels'],b['channels']):
   count+=1
   assert x['name']==y['name'] and x['nameHash']==y['nameHash'] and y['frameIndex']==at
   if name in check and y['name']==check[name][0]:
    values=check[name][1];assert len(values)==y['frameCount']
    for j,(weight,points) in enumerate(values):
     frame=b['shapes'][at+j]
     vs=b['vertices'][frame['firstVertex']:frame['firstVertex']+frame['vertexCount']]
     assert abs(b['fullWeights'][at+j]-weight)<1e-4 and np.allclose([[v['vertex'][k] for k in 'xyz'] for v in vs],points,atol=1e-7)
    report[name]=[wt for wt,_ in values]
   else:
    def get(s,idx):
     f=s['shapes'][idx];return s['vertices'][f['firstVertex']:f['firstVertex']+f['vertexCount']]
    assert get(a,x['frameIndex'])==get(b,at)
   at+=y['frameCount']
  assert at==len(b['shapes'])
 assert count==371 and len(report)==6
 print(n,count,report)
 (w/'delivery.json').write_text(json.dumps(dict(channels=count,meshes=names,frames=report,sha256=hashlib.sha256(out.read_bytes()).hexdigest()),indent=2))
