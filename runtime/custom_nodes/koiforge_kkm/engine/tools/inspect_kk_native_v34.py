"""Read PMX geometry and native KK head interfaces without writing game resources."""
from kkm_paths import configured
import json
import os
import struct
import hashlib
import sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
SOURCE=configured('KK_PMX_EXPORT')
OUTPUT=ROOT/'output/kk_head_alignment_v34'
sys.path[:0]=[str(ROOT/'runtime/kk_pmx_deps'),str(ROOT/'runtime/kk_package_audit_deps')]
import UnityPy
import pymeshio.pmx.reader


def read_pmx():
    # The packaged reader omits extra UV channels. Consume and retain them.
    original_init=pymeshio.pmx.reader.Reader.__init__
    def init_uv(self,ios,text_encoding,extended_uv,*indices):
        self.extended_uv=extended_uv
        original_init(self,ios,text_encoding,0,*indices)
    def read_vertex_uv(self):
        position,normal,uv=self.read_vector3(),self.read_vector3(),self.read_vector2()
        extra=[tuple(self.read_float() for _ in range(4)) for _ in range(self.extended_uv)]
        vertex=pymeshio.pmx.Vertex(position,normal,uv,self.read_deform(),self.read_float())
        vertex.additional_uv=extra
        return vertex
    pymeshio.pmx.reader.Reader.__init__=init_uv
    pymeshio.pmx.reader.Reader.read_vertex=read_vertex_uv
    return pymeshio.pmx.reader.read_from_file(str(SOURCE/'model.pmx'))


def vector(v):
    return [float(v.x),float(v.y),float(v.z)]


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    model=read_pmx()
    positions=np.array([[v.position.x,v.position.z,v.position.y] for v in model.vertices])
    defaults={}
    for pattern in json.loads((SOURCE/'KK_BlendShapeInfo.json').read_text(encoding='utf-8-sig')):
        if pattern['isDefault']:
            for name,weight in zip(pattern['blendShapeName'],pattern['blendShapeWeight']):
                if name in defaults:
                    assert defaults[name]==weight,(name,defaults[name],weight)
                defaults[name]=weight
    applied=[]
    for morph in model.morphs:
        if morph.name in defaults and morph.morph_type==1:
            weight=defaults[morph.name]/100
            for offset in morph.offsets:
                delta=offset.position_offset
                positions[offset.vertex_index]+=np.array([delta.x,delta.z,delta.y])*weight
            applied.append(morph.name)
    groups=[]
    cursor=0
    for index,material in enumerate(model.materials):
        indices=model.indices[cursor:cursor+material.vertex_count]
        cursor+=material.vertex_count
        selected=sorted(set(indices))
        if material.name.startswith(('cf_m_face','cf_m_mayuge','cf_m_noseline','cf_m_eyeline','cf_m_sirome','cf_m_hitomi','cf_m_tooth','cf_m_body')):
            remap={old:new for new,old in enumerate(selected)}
            # Swapping PMX Y/Z reflects winding, so reverse each triangle.
            faces=[[remap[indices[i+2]],remap[indices[i+1]],remap[indices[i]]] for i in range(0,len(indices),3)]
            groups.append({'name':material.name,'material_index':index,'source_vertex_indices':selected,'vertices':positions[selected].tolist(),'faces':faces,'uv':[[model.vertices[i].uv.x,1-model.vertices[i].uv.y] for i in selected],'texture':str(model.textures[material.texture_index]) if material.texture_index>=0 else (material.name+'_MT_CT.png' if (SOURCE/(material.name+'_MT_CT.png')).is_file() else None)})
    face=next(g for g in groups if g['name']=='cf_m_face_00')
    body=next(g for g in groups if g['name']=='cf_m_body')
    a={tuple(np.round(p,6)) for p in face['vertices']}
    b={tuple(np.round(p,6)) for p in body['vertices']}
    seam=sorted(a&b)
    head_bones=[{'name':bone.name,'parent_index':bone.parent_index,'pmx_position':vector(bone.position),'blender_position':[bone.position.x,bone.position.z,bone.position.y]} for bone in model.bones if bone.name.startswith(('cf_j_head','cf_j_neck','cf_s_head','cf_J_Face','cf_J_Eye','cf_J_hitomi'))]
    native=[]
    for name in ['bo_head_00.unity3d','bo_head_50.unity3d']:
        path=configured('KK_GAME')/'abdata/chara'/name
        environment=UnityPy.load(str(path))
        records=[]
        for obj in environment.objects:
            if obj.type.name=='Mesh':
                data=obj.read_typetree()
                raw_indices=struct.unpack('<'+'H'*(len(data['m_IndexBuffer'])//2),bytes(data['m_IndexBuffer']))
                triangles=sorted(tuple(sorted(raw_indices[i:i+3])) for i in range(0,len(raw_indices),3))
                topology_hash=hashlib.sha256(json.dumps(triangles,separators=(',',':')).encode()).hexdigest()
                records.append({'triangle_topology_sha256':topology_hash,'name':data['m_Name'],'path_id':obj.path_id,'vertices':data['m_VertexData']['m_VertexCount'],'index_buffer_bytes':len(data['m_IndexBuffer']),'channels':[c['name'] for c in data['m_Shapes']['channels']],'bone_hash_count':len(data['m_BoneNameHashes'])})
        native.append({'path':str(path),'unity_versions':sorted({a.unity_version for a in environment.assets}),'meshes':records})
    morphs=[{'name':m.name,'type':m.morph_type,'offset_count':len(m.offsets)} for m in model.morphs if m.name.startswith(('eye_face.','eye_line_u.','eye_line_l.','eye_siroL.','eye_siroR.'))]
    exported_triangles=sorted(tuple(sorted(f)) for f in face['faces'])
    exported_hash=hashlib.sha256(json.dumps(exported_triangles,separators=(',',':')).encode()).hexdigest()
    matches=[]
    for bundle in native:
        for mesh in bundle['meshes']:
            if mesh['name']=='cf_O_face':
                matches.append({'bundle':Path(bundle['path']).name,'path_id':mesh['path_id'],'face_vertices':mesh['vertices'],'export_face_unique_vertices':len(face['vertices']),'vertex_count_matches':mesh['vertices']==len(face['vertices']),'indexed_triangle_topology_matches':mesh['triangle_topology_sha256']==exported_hash,'native_face_channels':len(mesh['channels'])})
    face_settings={entry['Name']:entry['Value'] for entry in json.loads((SOURCE/'KK_ChaFileCustomFace.json').read_text(encoding='utf-8-sig'))}
    result={'source':str(SOURCE),'source_read_only':True,'exported_head_id':face_settings.get('headId'),'pmx_vertices':len(model.vertices),'pmx_bones':len(model.bones),'pmx_morphs':len(model.morphs),'pmx_materials':len(model.materials),'reference_pose':'exported default expression weights applied once per unique morph','default_morphs_applied':applied,'pmx_to_blender':'(x,y,z) -> (x,z,y), triangles reversed','head_bones':head_bones,'face_body_shared_seam_vertices':seam,'seam_count':len(seam),'native_bundles':native,'native_face_topology_candidates':matches,'export_eye_morphs':morphs,'native_identity_status':'candidate comparison only, count agreement does not identify customized head uniquely'}
    (OUTPUT/'native_inspection.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUTPUT/'reference_geometry.json').write_text(json.dumps({'groups':groups,'bones':head_bones,'seam':seam},ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'pmx':[len(model.vertices),len(model.bones),len(model.morphs)],'seam':len(seam),'candidates':matches},ensure_ascii=False))

if __name__=='__main__':
    main()
