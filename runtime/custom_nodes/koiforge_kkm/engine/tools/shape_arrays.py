"""Compute absolute shape bases and expression displacements without Blender."""
import json
import numpy as np

def export(root,out):
    kk=root/'resources/kk_blendshapes_v36'
    manifest=json.loads((kk/'source_manifest.json').read_text('utf8'))
    arrays={}
    with np.load(kk/'source_channels.npz') as source, np.load(out/'neutral_positions.npz') as fit:
        slider_file=out/'slider_key_transforms.npz'
        slider_matrices={}
        if slider_file.exists():
            with np.load(slider_file) as matrices:
                slider_matrices=dict(matrices)
        for r in manifest['renderers']:
            name,k=r['name'],r['prefix']
            if name not in fit: continue
            v=fit[name]
            base=source[k+'_base']
            shift=v-source[k+'_neutral']
            p=base+shift
            deltas=source[k+'_deltas']
            if name in slider_matrices:
                deltas=np.einsum('vij,kvj->kvi',slider_matrices[name],deltas)
                p=v-np.einsum('k,kvi->vi',r['default_weights'],deltas)

            if not np.isfinite(p).all() or not np.isfinite(deltas).all():
                raise ValueError(name)
            arrays[k+'_base']=p
            arrays[k+'_deltas']=deltas
            arrays[k+'_verify']=np.array(name in slider_matrices)
    np.savez(out/'shape_arrays_v1.npz',**arrays)
