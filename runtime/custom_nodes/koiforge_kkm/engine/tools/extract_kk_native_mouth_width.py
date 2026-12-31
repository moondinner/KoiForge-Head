"""Read the stock KK mouth-width track and bake its weighted translations."""
import argparse
import hashlib
import io
import json
import struct
from functools import lru_cache
from pathlib import Path

import numpy as np
from kk_head_geometry import local_matrix, read_parts
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler



def text_asset(environment, name):
    return next(o for o in environment.objects if o.type.name == 'TextAsset'
                and o.peek_name() == name).read_typetree()['m_Script']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('abdata', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    head = args.abdata / 'chara/bo_head_00.unity3d'
    controls = args.abdata / 'list/customshape.unity3d'
    environment = UnityPy.load(str(head))
    objects, renderers = read_parts(environment)
    rows = [line.split() for line in text_asset(UnityPy.load(str(controls)), 'cf_customhead').splitlines()]
    rows = [row for row in rows if row[0] == '42']
    bones = {row[1] for row in rows}
    assert bones == {'cf_J_Mouth_L', 'cf_J_Mouth_R'}
    assert all(row[2:] == ['1'] + ['0'] * 8 for row in rows)
    stream = io.BytesIO(text_asset(environment, 'cf_anmShapeHead_00').encode('utf8', 'surrogateescape'))
    tracks = {}
    for _ in range(struct.unpack('<i', stream.read(4))[0]):
        name = stream.read(stream.read(1)[0]).decode()
        tracks[name] = np.array([struct.unpack('<i9f', stream.read(40))
                                 for _ in range(struct.unpack('<i', stream.read(4))[0])])
    assert not stream.read(1)

    @lru_cache(None)
    def world(pid):
        data = objects[pid].read_typetree()
        parent = data['m_Father']['m_PathID']
        return (world(parent) if parent else np.eye(4)) @ local_matrix(data)

    arrays = {}
    for name in ('cf_O_face', 'cf_O_noseline', 'cf_O_tooth', 'o_tang'):
        renderer, mesh = renderers[name]
        bindings = renderer.read_typetree()
        mesh_data = mesh.read_typetree()
        handler = MeshHandler(mesh.read())
        handler.process()
        arrays[name + '_vertices'] = np.asarray(handler.m_Vertices)
        arrays[name + '_triangles'] = np.vstack(handler.get_triangles()).astype(int)
        game_object = objects[bindings['m_GameObject']['m_PathID']].read_typetree()
        transform = next(p['component']['m_PathID'] for p in game_object['m_Component']
                         if objects[p['component']['m_PathID']].type.name == 'Transform')
        mesh_inverse = np.linalg.inv(world(transform))
        skin = mesh_data['m_Skin']
        result = np.zeros((len(tracks['cf_J_Mouth_L']), len(skin), 3))
        indices = np.array([[v[f'boneIndex[{i}]'] for i in range(4)] for v in skin])
        weights = np.array([[v[f'weight[{i}]'] for i in range(4)] for v in skin])
        for index, reference in enumerate(bindings['m_Bones']):
            bone = objects[reference['m_PathID']].read_typetree()
            bone_name = objects[bone['m_GameObject']['m_PathID']].peek_name()
            if bone_name not in bones:
                continue
            track = tracks[bone_name]
            assert np.array_equal(track[:, 0], tracks['cf_J_Mouth_L'][:, 0])
            axis = (mesh_inverse @ world(bone['m_Father']['m_PathID']))[:3, 0]
            effective_weight = np.sum(weights * (indices == index), axis=1)
            result += (track[:, 1] - bone['m_LocalPosition']['x'])[:, None, None] * effective_weight[None, :, None] * axis
        arrays[name + '_deltas'] = result
    args.out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.out / 'native_width.npz', **arrays)
    report = dict(slider=42, mouth_depth_slider=43, affected_components=sorted(bones),
                  tracks={name: tracks[name][:, :2].tolist() for name in sorted(bones)},
                  source_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (head, controls)})
    (args.out / 'native_width.json').write_text(json.dumps(report, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
