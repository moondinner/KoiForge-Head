"""Extract real KK channel order and geometry deltas for expression retargeting."""
import json,sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import inspect_kk_native_v34 as kk
from UnityPy.helpers.MeshHelper import MeshHandler
OUT=ROOT/'output/kk_blendshapes_v36';OUT.mkdir(parents=True,exist_ok=True)
model=kk.read_pmx();source=kk.SOURCE
config=json.loads((source/'KK_BlendShapeInfo.json').read_text(encoding='utf-8-sig'))
defaults={}
for row in config:
 if row['isDefault']:
  for name,weight in zip(row['blendShapeName'],row['blendShapeWeight']):defaults[name]=weight/100
positions=np.array([[v.position.x,v.position.z,v.position.y] for v in model.vertices],dtype=np.float32)
# Multiple renderers may export the same channel name. Match offsets by vertex ownership.
morphs={}
for m in model.morphs:
 if m.morph_type==1:morphs.setdefault(m.name,[]).append(m)
material_groups=[];cursor=0
for material in model.materials:
 indices=model.indices[cursor:cursor+material.vertex_count];cursor+=material.vertex_count
 ids=sorted(set(indices));remap={old:new for new,old in enumerate(ids)}
 material_groups.append({'name':material.name,'indices':ids,'faces':[[remap[indices[i+2]],remap[indices[i+1]],remap[indices[i]]] for i in range(0,len(indices),3)]})
lookup={'cf_O_face':'cf_m_face_00','cf_O_mayuge':'cf_m_mayuge_00','cf_O_noseline':'cf_m_noseline_00','cf_O_eyeline':'cf_m_eyeline_00_up','cf_O_eyeline_low':'cf_m_eyeline_down','cf_Ohitomi_L':'cf_m_sirome_00','cf_Ohitomi_R':'cf_m_sirome_00','cf_Ohitomi_L02':'cf_m_hitomi_00_cf_Ohitomi_L02','cf_Ohitomi_R02':'cf_m_hitomi_00_cf_Ohitomi_R02','cf_O_namida_L':'cf_m_namida_00','cf_O_namida_M':'cf_m_namida_00','cf_O_namida_S':'cf_m_namida_00','cf_O_tooth':'cf_m_tooth','o_tang':'cf_m_tang'}
env=kk.UnityPy.load(str(kk.configured('KK_GAME')/'abdata/chara/bo_head_00.unity3d'))
arrays={};records=[];native_meshes={}
for obj in env.objects:
 if obj.type.name!='Mesh':continue
 typed=obj.read();data=obj.read_typetree();handler=MeshHandler(typed);handler.process()
 name=data['m_Name'];raw=np.array(handler.m_Vertices,dtype=np.float32)
 native_meshes[name]=(data,raw,handler)
for name,(data,raw,handler) in native_meshes.items():
 channels=data['m_Shapes']['channels']
 if not channels:continue
 prefix=f'r{len(records)}'
 choices=[g for g in material_groups if g['name']==lookup.get(name) and len(g['indices'])==len(raw)]
 if name in ['cf_Ohitomi_L','cf_Ohitomi_R']:
  sign=1 if name.endswith('_L') else -1
  choices=[g for g in choices if float(positions[g['indices'],0].mean())*sign>0]
 if choices:
  def score(group):
   ids=set(group['indices']);return sum(sum(o.vertex_index in ids for m in morphs[c['name']] for o in m.offsets) for c in channels if c['name'] in morphs)
  group=max(choices,key=score);ids=group['indices'];base=positions[ids].copy();faces=group['faces'];idmap={old:new for new,old in enumerate(ids)}
  matrix=np.linalg.lstsq(np.column_stack((raw,np.ones(len(raw)))),base,rcond=None)[0]
  residual=float(np.linalg.norm(np.column_stack((raw,np.ones(len(raw))))@matrix-base,axis=1).mean())
 else:
  # Hidden optional canine geometry shares the tooth object's native coordinate frame.
  tooth_raw=native_meshes['cf_O_tooth'][1]
  tooth_group=next(g for g in material_groups if g['name']=='cf_m_tooth')
  matrix=np.linalg.lstsq(np.column_stack((tooth_raw,np.ones(len(tooth_raw)))),positions[tooth_group['indices']],rcond=None)[0]
  base=(np.column_stack((raw,np.ones(len(raw))))@matrix).astype(np.float32)
  faces=[[int(c),int(b),int(a)] for submesh in handler.get_triangles() for a,b,c in submesh]
  ids=[];idmap={};residual=None
 deltas=[];methods=[]
 for channel in channels:
  delta=np.zeros_like(base)
  if choices and channel['name'] in morphs:
   candidates=morphs[channel['name']]
   scores=[sum(o.vertex_index in idmap for o in m.offsets) for m in candidates]
   if max(scores)>0 and scores.count(max(scores))>1:raise ValueError('同名形态键对应多个相同网格 '+channel['name'])
   for offset in candidates[scores.index(max(scores))].offsets:
    if offset.vertex_index in idmap:
     d=offset.position_offset;delta[idmap[offset.vertex_index]]=(d.x,d.z,d.y)
   methods.append('PMX character-space delta')
  else:
   frame=data['m_Shapes']['shapes'][channel['frameIndex']+channel['frameCount']-1]
   for entry in data['m_Shapes']['vertices'][frame['firstVertex']:frame['firstVertex']+frame['vertexCount']]:
    d=entry['vertex'];delta[entry['index']]=np.array([d['x'],d['y'],d['z']])@matrix[:3]
   methods.append('native delta transformed with fitted tooth coordinate frame')
  deltas.append(delta)
 deltas=np.array(deltas,dtype=np.float32)
 if name=='cf_O_face':
  names=[c['name'] for c in channels]
  cl,op=[deltas[names.index('kuti_face.f00_def_'+part)] for part in ('cl','op')]
  if not np.any(np.linalg.norm(op-cl,axis=1)>1e-6):raise ValueError('主脸缺少有效开闭口形态，请重新导出完整表情')
 neutral=base+sum((d*defaults.get(c['name'],0.) for c,d in zip(channels,deltas)),np.zeros_like(base))
 arrays[prefix+'_base']=base;arrays[prefix+'_neutral']=neutral;arrays[prefix+'_deltas']=deltas;arrays[prefix+'_faces']=np.array(faces,dtype=np.int32)
 arrays[prefix+'_uv']=np.array([[model.vertices[i].uv.x,1-model.vertices[i].uv.y] for i in ids],dtype=np.float32) if ids else np.zeros((len(base),2),dtype=np.float32)
 records.append({'name':name,'prefix':prefix,'vertices':len(base),'channels':[c['name'] for c in channels],'default_weights':[defaults.get(c['name'],0.) for c in channels],'methods':methods,'native_coordinate_fit_mean_error':residual,'source_global_vertices':ids})
np.savez_compressed(OUT/'source_channels.npz',**arrays)
(OUT/'source_manifest.json').write_text(json.dumps({'source':str(source),'native_bundle':'bo_head_00.unity3d','renderers':records,'patterns':config,'native_channel_count':sum(len(r['channels']) for r in records)},ensure_ascii=False,indent=2),encoding='utf-8')
print([(r['name'],len(r['channels']),r['vertices']) for r in records]);print('Total',sum(len(r['channels']) for r in records))
