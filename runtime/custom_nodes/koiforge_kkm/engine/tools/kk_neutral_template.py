"""Prepare the fixed KK export, projection and semantic landmarks once."""
from kkm_paths import configured
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

import fit_kk_photo01_face as kk

ROOT = kk.ROOT
BLENDER_SCRIPT = ROOT / 'tools/build_kk_photo01_face.py'
MOUTH = [1184, 1197, 1269]
NOSE = 1458


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf8')


def contours(mask):
    return cv2.findContours(mask.astype('uint8'), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]


def components(mask, count, description):
    curves = sorted(contours(mask), key=cv2.contourArea, reverse=True)
    if len(curves) < count or cv2.contourArea(curves[count-1]) < 1:
        raise ValueError(f'缺少完整分区：{description}')
    if len(curves)>count and cv2.contourArea(curves[count]) > .25*cv2.contourArea(curves[count-1]):
        raise ValueError(f'分区含多余的大块区域：{description}')
    output = []
    for curve in sorted(curves[:count], key=lambda c: cv2.boundingRect(c)[0]):
        area = np.zeros(mask.shape, np.uint8)
        cv2.drawContours(area, [curve], -1, 1, -1)
        output.append(area.astype(bool))
    return output


def center(mask):
    y, x = np.nonzero(mask)
    return np.array([x.mean(), y.mean()])


def dependencies():
    folder = configured('KK_PMX_EXPORT')
    textures = ['cf_m_mayuge_00', 'cf_m_eyeline_00_up', 'cf_m_eyeline_down', 'cf_m_noseline_00',
                'cf_m_hitomi_00_cf_Ohitomi_L02','cf_m_hitomi_00_cf_Ohitomi_R02']
    files = [Path(__file__), Path(kk.__file__), ROOT/'tools/inspect_kk_native_v34.py',
             kk.KK/'source_manifest.json', kk.KK/'source_channels.npz', folder/('skin.json' if (folder/'skin.json').is_file() else 'model.pmx'),
             ROOT/'resources/kk_head_alignment_v34/reference_geometry.json',
             ROOT/'resources/kk_head_alignment_v34/native_inspection.json']
    return {('pmx/' + p.name if p.parent == folder else p.relative_to(ROOT).as_posix()): digest(p)
            for p in files + [folder/(n+'_MT_CT.png') for n in textures]}


def prepare(directory):
    records, seam = kk.meshes()
    face = records['cf_O_face']
    if face['pos'].shape != (2695, 3) or face['faces'].shape != (5062, 3):
        raise ValueError('KK 主脸模板拓扑与已登记版本不一致')
    info = kk.read(ROOT/'resources/kk_head_alignment_v34/native_inspection.json')
    from_bundle = next(m for m in info['native_face_topology_candidates'] if m['bundle']=='bo_head_00.unity3d')
    native = next(m for b in info['native_bundles'] if Path(b['path']).name=='bo_head_00.unity3d'
                  for m in b['meshes'] if m['path_id']==from_bundle['path_id'])
    triangles = sorted(tuple(sorted(row)) for row in face['faces'].tolist())
    topology = hashlib.sha256(json.dumps(triangles,separators=(',',':')).encode()).hexdigest()
    if topology != native['triangle_topology_sha256']:
        raise ValueError('当前模板的主脸索引与 bo_head_00 核对失败')
    face['original'] = face['pos']
    crown, polygons = kk.skull_preview(face)
    visible, _ = kk.native_features(records)
    crown_contour = cv2.convexHull(kk.project(crown).round().astype(np.int32))
    cap = np.zeros((kk.N,kk.N),np.uint8)
    cv2.fillConvexPoly(cap,crown_contour,1)
    eye_masks = components(visible['eyes'],2,'KK 双眼')
    eyes = np.stack([center(m) for m in eye_masks])
    y0, y1 = np.where(visible['eyes'])[0][[0,-1]]
    mouth = kk.project(face['pos'][MOUTH])
    rows, cols = np.indices(cap.shape)
    ears = (visible['surface'] & ~visible['skin'] & (rows>y0-.15*(y1-y0)) &
            (rows<mouth[1,1]) & (abs(cols-kk.ORIGIN[0])>.79*np.diff(eyes[:,0])[0]))
    ear_masks = components(ears,2,'KK 双耳')
    jaw = visible['skin'].copy()
    jaw[:int(y0-.15*(y1-y0))] = visible['surface'][:int(y0-.15*(y1-y0))]
    silhouette = jaw | cap.astype(bool)
    np.savez_compressed(directory/'masks.npz',skin=silhouette,eyes=visible['eyes'],brows=visible['brows'],
                        ears=ear_masks[0]|ear_masks[1])
    write(directory/'crown.json',dict(vertices=crown.tolist(),faces=polygons))
    write(directory/'landmarks.json',dict(nose=kk.project(face['pos'][[NOSE]])[0].tolist(),
          mouth=mouth.tolist(),nose_index=NOSE,mouth_indices=MOUTH,body_contacts=seam.tolist(),
          topology_sha256=topology,native_eye_centers=eyes.tolist()))
    skin = configured('KK_PMX_EXPORT')/'skin.json'
    if skin.is_file():
        source = kk.read(skin)
        write(directory/'weights.json', {name:source[name] for name in records})
        return
    import inspect_kk_native_v34 as reader
    model=reader.read_pmx()
    weights={}
    for name, record in records.items():
        part=[]
        for index in record['ids']:
            deform=model.vertices[index].deform
            if type(deform).__name__!='Bdef4':
                raise ValueError('模板蒙皮类型与导出不一致')
            entries={}
            for j in range(4):
                w=getattr(deform,f'weight{j}')
                if w>0:
                    bone=model.bones[getattr(deform,f'index{j}')].name
                    entries[bone]=entries.get(bone,0)+w
            part.append(entries)
        weights[name]=part
    write(directory/'weights.json',weights)


def template(directory):
    directory=directory.resolve()
    inputs=dependencies()
    if not directory.exists():
        directory.parent.mkdir(exist_ok=True,parents=True)
        with TemporaryDirectory(dir=directory.parent,prefix='.kk-template-') as work:
            stage=Path(work)/'template'
            stage.mkdir()
            prepare(stage)
            write(stage/'manifest.json',dict(inputs=inputs,outputs={p.name:digest(p) for p in stage.iterdir()}))
            try:
                stage.rename(directory)
            except OSError:
                if not directory.is_dir():
                    raise
    manifest=kk.read(directory/'manifest.json')
    if inputs!=manifest['inputs'] or any(digest(directory/n)!=h for n,h in manifest['outputs'].items()):
        raise ValueError('KK 模板来源或缓存已变化，请用 --template 指定新的模板目录。')
    return directory
