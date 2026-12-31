"""Build the neutral KKM input directly from local Unity meshes and materials."""
import hashlib
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

ROOT = Path(__file__).resolve().parents[1]
GAME = Path(os.environ['KK_GAME']) / 'abdata/chara'
ASSETS = Path(os.environ['KK_PMX_EXPORT'])
# Indexed contact ring of the supported 2695 vertex face.
CONTACT = [1870,1872,1871,1876,1878,2318,1884,1886,1888,2323,1890,1892,
           1033,1894,1032,553,551,548,1023,549,556,570,559,568]
MATERIALS = [
    ('eyebrow','mayuge','mayuge_00'),
    ('eyeline_up','eyeline_up','eyeline_00_up'),
    ('eyeline_down','eyeline_down','eyeline_down'),
    ('nose','noseline','noseline_00'),
    ('eye','hitomi','hitomi_00_cf_Ohitomi_L02'),
    ('eye','hitomi','hitomi_00_cf_Ohitomi_R02'),
]


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode())


def materials():
    ASSETS.mkdir(exist_ok=True, parents=True)
    for bundle, name, output in MATERIALS:
        path = GAME / f'mt_{bundle}_00.unity3d'
        target = f'cw_t_{name}_000'
        env = UnityPy.load(str(path))
        tex = next((t for t in (o.read() for o in env.objects if o.type.name == 'Texture2D')
                    if t.m_Name == target), None)
        if tex is None or (tex.m_Width, tex.m_Height) != (512,512):
            raise ValueError('不支持的原生纹理 ' + target)
        data = tex.get_image_data()
        if tex.m_TextureFormat == 25:
            image = Image.frombytes('RGBA', (512,512), data, 'bcn', 7)
        elif tex.m_TextureFormat == 4:
            image = Image.frombytes('RGBA', (512,512), data)
        else:
            raise ValueError('不支持的原生纹理格式 ' + target)
        image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(ASSETS / f'cf_m_{output}_MT_CT.png')


def default(name):
    if '_def_' not in name:
        return 0.
    if name.startswith('eye_'):
        return .81 if name.endswith('_op') else .19
    if name.startswith('mayuge.'):
        return float(name.endswith('_op'))
    return float(name.startswith('kuti_') and name.endswith('_cl'))


def build():
    materials()
    env = UnityPy.load(str(GAME / 'bo_head_00.unity3d'))
    bones = {}
    for obj in env.objects:
        if obj.type.name == 'SkinnedMeshRenderer':
            renderer = obj.read()
            bones[renderer.m_Mesh.path_id] = [p.read().m_GameObject.read().m_Name for p in renderer.m_Bones]
    records, arrays, groups, weights = [], {}, [], {}
    face = None
    cursor = 0
    # Use one frame for the face, eyelids, lashes and eyes. Per-part registration
    # shifts the lash surface relative to the eye across blink poses.
    scale = np.array([-.836, -.88, .834], np.float32)
    offset = np.array([0., .016, 1.346], np.float32)
    for obj in env.objects:
        if obj.type.name != 'Mesh':
            continue
        mesh = obj.read()
        name = mesh.m_Name
        shapes = obj.read_typetree()['m_Shapes']
        channels = shapes['channels']
        iris = name in ('cf_Ohitomi_L02','cf_Ohitomi_R02')
        if not channels and not iris:
            continue
        h = MeshHandler(mesh)
        h.process()
        base = np.asarray(h.m_Vertices, np.float32)[:, [0,2,1]] * scale + offset
        faces = np.array(h.m_IndexBuffer, np.int32).reshape(-1,3)[:, ::-1]
        uv = np.array(h.m_UV0, np.float32)
        ids = list(range(cursor, cursor + len(base)))
        cursor += len(base)
        if 'namida' not in name and 'canine' not in name:
            names = bones[obj.path_id]
            weights[name] = [{names[i]: v for i,v in zip(idx, values) if v>0}
                             for idx,values in zip(h.m_BoneIndices,h.m_BoneWeights)]
        if iris:
            material = 'cf_m_hitomi_00_' + name
            groups.append(dict(name=material, texture=material+'_MT_CT.png', vertices=base.tolist(),
                               faces=faces.tolist(), uv=uv.tolist(), source_vertex_indices=ids))
            continue
        key = 'r' + str(len(records))
        labels = [c['name'] for c in channels]
        defaults = [default(n) for n in labels]
        deltas = np.zeros((len(labels),len(base),3), np.float32)
        for delta,channel in zip(deltas,channels):
            frame = shapes['shapes'][channel['frameIndex']+channel['frameCount']-1]
            first = frame['firstVertex']
            for row in shapes['vertices'][first:first+frame['vertexCount']]:
                d = row['vertex']
                delta[row['index']] = scale * [d['x'],d['z'],d['y']]
        neutral = base + sum((v*w for v,w in zip(deltas,defaults)), np.zeros_like(base))
        for suffix, data in zip(['base','neutral','faces','uv','deltas'],[base,neutral,faces,uv,deltas]):
            arrays[key+'_'+suffix] = data
        records.append(dict(name=name, prefix=key, vertices=len(base), channels=labels,
                            default_weights=defaults, methods=['native']*len(labels),
                            source_global_vertices=ids))
        if name == 'cf_O_face':
            topology = sorted(tuple(sorted(f)) for f in faces.tolist())
            digest = hashlib.sha256(json.dumps(topology,separators=(',',':')).encode()).hexdigest()
            if digest != '3f60edfefc3f1c12bf4900b61aa96b7fdb8798ac449c83286e59ae313566cc2f':
                raise ValueError('原生主脸拓扑不兼容，无法定位颈部接缝')
            opened, closed = (deltas[labels.index('kuti_face.f00_def_'+k)] for k in ('op','cl'))
            if not np.any(np.linalg.norm(opened-closed, axis=1)>1e-6):
                raise ValueError('原生主脸没有有效开闭口形态')
            face = dict(path_id=obj.path_id, name=name, triangle_topology_sha256=digest)
            seam = sorted(neutral[CONTACT].astype(float).round(6).tolist())
    if face is None:
        raise ValueError('缺少原生主脸模型')
    folder = ROOT/'output/kk_blendshapes_v36'
    write(folder/'source_manifest.json', dict(source='native',native_bundle='bo_head_00.unity3d',
          renderers=records,patterns=[],native_channel_count=sum(len(r['channels']) for r in records)))
    np.savez_compressed(folder/'source_channels.npz', **arrays)
    folder = ROOT/'output/kk_head_alignment_v34'
    write(folder/'reference_geometry.json',dict(groups=groups,seam=seam))
    write(folder/'native_inspection.json',dict(source='native',native_bundles=[
        dict(path='bo_head_00.unity3d',meshes=[face])],native_face_topology_candidates=[
        dict(bundle='bo_head_00.unity3d',path_id=face['path_id'])]))
    write(ASSETS/'skin.json',weights)


if __name__ == '__main__':
    build()
