"""K0.5 native face and nose slots, derived from research/head/dsw_skin/build.py."""
import sys
from pathlib import Path
import hashlib, json, zipfile
import numpy as np
from PIL import Image
import UnityPy
from targets import extract
base=Path(sys.argv[1])
name=sys.argv[2]
job=json.loads((base/'jobs.json').read_bytes())[name]
src=Path(job['source'])
profile=extract(job['ref'],job['mask'])
print(profile,flush=True)
sha=lambda data:hashlib.sha256(data).hexdigest()
slug='kf05_palette_'+name
dest=base/'delivery'/(slug+'.zipmod')
ab='chara/koiforge/'+slug+'.unity3d'
with zipfile.ZipFile(src) as z:
    manifest,unity,table=z.namelist()
    env=UnityPy.load(z.read(unity))
    csv=z.read(table).decode('utf-8-sig').splitlines()
objs={o.path_id:o for o in env.objects}
mesh=objs[5871730645604676192]
rend=objs[4798122771220442436]
m=mesh.read_typetree()
r=rend.read_typetree()
subs=m['m_SubMeshes']
assert [s['indexCount']//3 for s in subs]==[0,3480,196,552,834]
mats=r['m_Materials']
def atlas(slot):
    mat=objs[mats[slot]['m_PathID']].read_typetree()
    p=dict(mat['m_SavedProperties']['m_TexEnvs'])['_MainTex']['m_Texture']
    return np.asarray(objs[p['m_PathID']].read().image.convert('RGB'))
# Take the skin tint out of the feature atlas. The KK color mask supplies live skin.
def detail(slot):
    rgb=atlas(slot)
    tone=np.median(rgb[::8,::8],axis=(0,1))
    print('base',slot,tone)
    rel=np.minimum((rgb.astype(np.float32)+14.025)/(tone+14.025),1)
    return np.power(rel,2.4).astype(np.float32)
art=np.minimum.reduce([detail(i) for i in [1,3,4]])
art=np.asarray(Image.fromarray(np.rint(art*255).astype('uint8')).resize((1024,1024),Image.Resampling.LANCZOS),dtype=np.float32)/255.
# Keep the original index order for every triangle. Only oral cavity stays unlit.
idx=bytes(m['m_IndexBuffer'])
def part(i):
    k=subs[i];start=k['firstByte']
    return idx[start:start+2*k['indexCount']]
skin=b''.join(part(i) for i in [1,3,4])
oral=part(2)
assert len(idx)==len(skin)+len(oral)
m['m_IndexBuffer']=list(skin+oral)
m['m_SubMeshes']=[dict(subs[0],indexCount=len(skin)//2,vertexCount=m['m_VertexData']['m_VertexCount']),dict(subs[2],firstByte=len(skin))]
r['m_Materials']=[mats[0],mats[2]]
mesh.save_typetree(m)
rend.save_typetree(r)
# The nose is a transparent detail drawn above the face. Restore its sole
# native slot; leaving a second material makes Unity draw the last submesh twice.
nose_renderer=objs[2485925464328548731]
nose_r=nose_renderer.read_typetree()
nose_mesh=objs[nose_r['m_Mesh']['m_PathID']]
nose_m=nose_mesh.read_typetree()
assert nose_m['m_Name']=='cf_O_noseline'
assert [s['indexCount'] for s in nose_m['m_SubMeshes']]==[0,420]
assert nose_m['m_SubMeshes'][1]['firstByte']==0
assert nose_m['m_VertexData']['m_VertexCount']==90
native_nose,flat_nose=nose_r['m_Materials']
def check_nose_material(objects):
    mat=objects[native_nose['m_PathID']].read_typetree()
    assert mat['m_Name']=='cf_m_noseline_00'
    shader=objects[mat['m_Shader']['m_PathID']].read_typetree()['m_ParsedForm']['m_Name']
    assert shader=='Shader Forge/toon_nose_lod0'
    return shader
check_nose_material(objs)
assert 'fixed_cf_O_noseline' in objs[flat_nose['m_PathID']].read_typetree()['m_Name']
nose_m['m_SubMeshes']=nose_m['m_SubMeshes'][1:]
nose_r['m_Materials']=[native_nose]
nose_mesh.save_typetree(nose_m)
nose_renderer.save_typetree(nose_r)
# Soften translucent warm cheek tints, preserving dark ink.
fade=np.clip((art.min(2)-.32)/.28,0,1)*np.clip((art[:,:,0]-art[:,:,1])/.04,0,1)
art+=(1-art)*fade[:,:,None]*(1-profile['blush'])
# Compensate RX22 contrast in RGB only. Keep transparent pixels, highlights and alpha.
lut=np.rint(np.interp(np.arange(256),[0,16,36,64,100,140,180,220,255],[0,44,78,97,117,142,171,205,248])).astype('uint8')
eyes={}
for obj in objs.values():
    if obj.type.name!='Texture2D' or not any('cf_Ohitomi_'+side+'02_0_texture' in obj.peek_name() for side in 'LR'):continue
    tex=obj.read()
    assert tex.m_TextureFormat==4
    rgba=np.array(tex.image.convert('RGBA'))
    for k,delta in enumerate([4,22,14]):
        curve=np.clip(lut.astype(float)+delta*np.interp(np.arange(256),[0,30,180,245,255],[0,1,1,.22,0]),0,255).round().astype('uint8')
        rgba[:,:,k]=curve[rgba[:,:,k]]
    tex.set_image(Image.fromarray(rgba),target_format=4,mipmap_count=tex.m_MipCount)
    tex.save()
    eyes[obj.path_id]=sha(rgba.tobytes())
assert len(eyes)==2
expected={}
for tid in (4156981771398184683,864350502193014620):
    tex=objs[tid].read()
    assert tex.m_ColorSpace==0 and tex.m_Name in ('cf_face_00_t','cf_face_00_t_low')
    data=np.array(tex.image.convert('RGBA'))
    data[:,:,:3]=np.rint(data[:,:,:3]*art).astype('uint8')
    picture=Image.fromarray(data)
    expected[tid]=sha(picture.tobytes())
    tex.set_image(picture,target_format=4,mipmap_count=11)
    # UnityPy stops at 4x4. Complete the uncompressed RGBA32 mip chain.
    if tex.m_MipCount==9:
        tail=b''.join(picture.resize((size,size),Image.Resampling.BICUBIC).transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes() for size in [2,1])
        tex.image_data=bytes(tex.image_data)+tail
        tex.m_CompleteImageSize=len(tex.image_data)
        tex.m_MipCount=11
    tex.save()
for obj in objs.values():
    if obj.type.name=='AssetBundle':
        meta=obj.read_typetree()
        meta.update(m_Name=ab,m_AssetBundleName=ab)
        obj.save_typetree(meta)
bundle,=env.files.values()
stream,=bundle.files.values()
bundle.files={'CAB-'+sha(slug.encode())[:32]:stream}
blob=bundle.save(packer='lz4')
row=csv[-1].split(',')
row[0]=str(710000+int(sha(name.encode())[:8],16)%800000)
row[3]='KF05 Palette '+name
row[5]=row[11]=ab
csv[-1]=','.join(row)
manifest=f'<manifest schema-ver="1"><guid>koiforge.k05.palette.{name}</guid><name>KF05 Palette {name}</name><version>1.0</version><author>KoiForge</author><description>Native KK skin palette</description><game>Koikatsu</game></manifest>'
with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED) as z:
    z.writestr('manifest.xml',manifest.encode())
    z.writestr('abdata/'+ab,blob)
    z.writestr('abdata/list/characustom/koiforge/'+slug+'.csv',('\n'.join(csv)+'\n').encode('utf-8-sig'))
with zipfile.ZipFile(dest) as z:
    assert z.testzip() is None
    rep={o.path_id:o for o in UnityPy.load(z.read('abdata/'+ab)).objects}
    for tid,h in eyes.items():assert sha(rep[tid].read().image.convert("RGBA").tobytes())==h
    for tid,h in expected.items():
        tex=rep[tid].read()
        assert tex.m_MipCount==11 and sha(tex.image.convert('RGBA').tobytes())==h
    assert rep[rend.path_id].read_typetree()['m_Materials']==[mats[0],mats[2]]
    readback=rep[mesh.path_id].read_typetree()
    assert bytes(readback['m_IndexBuffer'])==skin+oral
    assert readback['m_VertexData']==m['m_VertexData'] and readback['m_Shapes']==m['m_Shapes']
    assert [i['indexCount']//3 for i in readback['m_SubMeshes']]==[4866,196]
    assert rep[nose_renderer.path_id].read_typetree()['m_Materials']==[native_nose]
    rebuilt_nose=rep[nose_mesh.path_id].read_typetree()
    for key in ('m_VertexData','m_IndexBuffer','m_Shapes','m_SubMeshes','m_BindPose'):
        assert rebuilt_nose[key]==nose_m[key],key
    nose=dict(shader=check_nose_material(rep),triangles=140,slots=1,vertices=90)
    for pathid,original in objs.items():
        if original.type.name=='Mesh':
            a=original.read_typetree()
            b=rep[pathid].read_typetree()
            for key in ('m_VertexData','m_Shapes','m_BindPose','m_IndexBuffer'):
                if pathid==mesh.path_id and key=='m_IndexBuffer':
                    assert bytes(b[key])==skin+oral
                    continue
                assert a[key]==b[key],(a['m_Name'],key)
    result=dict(profile=profile,nose=nose,source=str(src),source_sha256=sha(src.read_bytes()),zipmod=dest.name,sha256=sha(dest.read_bytes()),textures=expected,triangles=[4866,196],row=row)
    (base/('report_'+name+'.json')).write_text(json.dumps(result,indent=2,ensure_ascii=False),'utf8')
    print(result['sha256'])
