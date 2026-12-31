"""KK world-space neck boundary, after joining UV splits for measurement only."""
import numpy as np
from collections import Counter,defaultdict

def ring(v,t):
    _,ids,rev=np.unique(v.round(5),axis=0,return_index=True,return_inverse=True)
    faces=rev.ravel()[t]
    edges=Counter(tuple(sorted(pair)) for tri in faces for pair in zip(tri,(tri[1],tri[2],tri[0])))
    adj=defaultdict(set)
    for (i,j),n in edges.items():
        if n==1:
            adj[i].add(j)
            adj[j].add(i)
    candidates=[]
    while adj:
        stack=[next(iter(adj))]
        seen=set()
        while stack:
            i=stack.pop()
            if i in seen:continue
            seen.add(i)
            stack.extend(adj.pop(i,set()))
        if len(seen) not in (24,26):continue
        points=v[ids[list(seen)]].astype(float)
        x,y,z=points.mean(0)
        w,d,h=np.ptp(points,axis=0)
        if abs(x)<.015 and abs(y)<.06 and 1.15<z<1.75 and .04<w<.105 and .04<d<.105 and h<.065:
            # Start at the front of the neck and progress towards positive X.
            candidates.append(points[np.argsort(np.arctan2(points[:,0]-x,y-points[:,1]))])
    return candidates[0] if len(candidates)==1 else None


"""Native face boundary shared by fitting and Blender postprocessing."""
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec
import numpy as np


def native_rim(vertices, triangles):
    # Assembly measures the topological rim after joining coincident UV splits.
    points = ring(vertices, triangles)
    if points is None or len(points) != 26:
        raise ValueError('原生头型颈口边界不完整')
    distance = np.linalg.norm(vertices[:, None] - points, axis=2)
    mask = distance.min(axis=1) < 1e-6
    return points, mask


