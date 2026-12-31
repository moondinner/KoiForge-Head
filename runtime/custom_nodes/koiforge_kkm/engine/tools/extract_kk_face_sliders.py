"""Extract read-only stock KK slider tracks and renderer skinning data."""
import argparse
import hashlib
import io
import json
import struct
from pathlib import Path

import numpy as np
from kk_head_geometry import local_trs, read_parts
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

from extract_kk_native_mouth_width import text_asset


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('abdata', type=Path)
    cli.add_argument('out', type=Path)
    args = cli.parse_args()
    head = args.abdata / 'chara/bo_head_00.unity3d'
    controls = args.abdata / 'list/customshape.unity3d'
    env = UnityPy.load(str(head))
    objects, renderers = read_parts(env)
    rows = [line.split() for line in text_asset(UnityPy.load(str(controls)), 'cf_customhead').splitlines()]
    stream = io.BytesIO(text_asset(env, 'cf_anmShapeHead_00').encode('utf8', 'surrogateescape'))
    tracks = {}
    for _ in range(struct.unpack('<i', stream.read(4))[0]):
        name = stream.read(stream.read(1)[0]).decode()
        frames = np.array([struct.unpack('<i9f', stream.read(40))
                           for _ in range(struct.unpack('<i', stream.read(4))[0])])
        if np.any(np.diff(frames[:, 0]) <= 0):
            raise ValueError(f'Invalid stock head track {name}')
        tracks[name] = frames
    assert not stream.read(1)
    transforms, names, parents, rest = {}, [], [], []

    def bone(pid):
        if pid not in transforms:
            data = objects[pid].read_typetree()
            parent = data['m_Father']['m_PathID']
            if parent:
                bone(parent)
            index = len(names)
            transforms[pid] = index
            names.append(objects[data['m_GameObject']['m_PathID']].peek_name())
            parents.append(transforms[parent] if parent else -1)
            rest.append(local_trs(data))
        return transforms[pid]

    arrays, parts = {}, {}
    for name, (renderer, mesh) in renderers.items():
        if name not in {'cf_O_face', 'cf_O_noseline', 'cf_O_mayuge', 'cf_O_eyeline', 'cf_O_eyeline_low',
                        'cf_Ohitomi_L', 'cf_Ohitomi_R', 'cf_Ohitomi_L02', 'cf_Ohitomi_R02', 'cf_O_tooth', 'o_tang'}:
            continue
        binding, data = renderer.read_typetree(), mesh.read_typetree()
        game_object = objects[binding['m_GameObject']['m_PathID']].read_typetree()
        transform = next(p['component']['m_PathID'] for p in game_object['m_Component']
                         if objects[p['component']['m_PathID']].type.name == 'Transform')
        part_bones = np.array([bone(ref['m_PathID']) for ref in binding['m_Bones']])
        parts[name] = bone(transform)
        handler = MeshHandler(mesh.read())
        handler.process()
        arrays[name + '_positions'] = np.asarray(handler.m_Vertices)
        arrays[name + '_faces'] = np.vstack(handler.get_triangles()).astype(int)
        skin = data['m_Skin']
        arrays[name + '_weights'] = np.array([[v[f'weight[{j}]'] for j in range(4)] for v in skin])
        ids = np.array([[v[f'boneIndex[{j}]'] for j in range(4)] for v in skin])
        arrays[name + '_bones'] = part_bones[ids]
    for name, frames in tracks.items():
        arrays['track_' + name] = frames
    arrays.update(rest=np.array(rest), parents=np.array(parents))
    args.out.mkdir()
    np.savez_compressed(args.out / 'native.npz', **arrays)
    report = dict(names=names, parts=parts, rows=rows,
                  sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (head, controls)})
    (args.out / 'source.json').write_text(json.dumps(report, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
