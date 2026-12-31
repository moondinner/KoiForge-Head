"""Head's K0.3 upper-lash solver, based on exp001/regionFit/tools/lash_region.

Predict contact at texture boundaries before writing the first candidate.
Keep saved-model replay and the independent acceptance grids separate.
"""
import argparse
import hashlib
import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

LIMITS = dict(open=.005, closed=.0075)
CLEARANCE = .00008
TOL = 1e-6
ALPHA = .55


@lru_cache(maxsize=8)
def triangle_grid(density):
    """Barycentric samples and each nearest-neighbour edge exactly once."""
    if density < 1:
        raise ValueError("采样密度必须为正数")
    points = [(i, j) for i in range(density + 1) for j in range(density + 1 - i)]
    nodes = {point: k for k, point in enumerate(points)}
    grid = np.array([(i, j, density - i - j) for i, j in points], dtype=float) / density
    edges = np.array([(k, nodes[i + di, j + dj]) for (i, j), k in nodes.items()
                      for di, dj in ((0, 1), (1, 0), (1, -1))
                      if (i + di, j + dj) in nodes], dtype=np.intp).T
    return grid, edges


def visible_samples(density, triangle_uv, alpha, *, boundary=False):
    """Add samples inside grid edges that cross the visible texture boundary."""
    def visible(weights):
        uv = weights @ triangle_uv
        y, x = np.clip((uv[:, ::-1] * alpha.shape).astype(int), 0, np.array(alpha.shape) - 1).T
        return alpha[y, x] > ALPHA

    grid, (left, right) = triangle_grid(density)
    mask = visible(grid)
    if not boundary:
        return grid[mask]
    crossing = mask[left] != mask[right]
    if not crossing.any():
        return grid[:0]
    a, b = grid[left[crossing]], grid[right[crossing]]
    extra = np.vstack([a + (b - a) * step for step in (.25, .5, .75)])
    return extra[visible(extra)]


def offsets(count, ids, gaps, *, residual=False):
    if not len(gaps) or not np.isfinite(gaps).all():
        raise ValueError("上睫毛缺少有效的皮肤间距采样")
    delta = np.zeros(count)
    take = gaps < (-TOL if residual else CLEARANCE)
    np.maximum.at(delta, ids[take].ravel(), np.repeat(CLEARANCE - gaps[take], 3))
    return delta


def endpoints(needed):
    """Project each local lower bound onto the two native blink endpoints."""
    opened = np.zeros_like(next(iter(needed.values())))
    closed = np.zeros_like(opened)
    for t in sorted(needed, key=lambda amount: (amount not in (0., 1.), amount)):
        if not 0 <= t <= 1:
            raise ValueError("无效的眨眼姿态")
        shortage = np.maximum(0, needed[t] - ((1-t)*opened + t*closed))
        correction = shortage / ((1-t)**2 + t**2)
        opened += (1-t)*correction
        closed += t*correction
    return opened, closed


def within_limits(opened, closed):
    return (np.all(opened >= 0) and np.all(closed >= 0)
            and opened.max() <= LIMITS["open"] and closed.max() <= LIMITS["closed"])


def stats(gaps, no_hit):
    return dict(samples=len(gaps), no_hit=no_hit, occluded=int(np.count_nonzero(gaps < -TOL)),
                minimum_gap=float(gaps.min()) if len(gaps) else None)


def predict_edges(poses, opened, closed, probe):
    """Test the provisional endpoint motion without editing the mesh or its shape keys."""
    bounds, measured = {}, {}
    for t in poses:
        forward = (1 - t) * opened + t * closed
        ids, gaps, no_hit = probe(t, 55 if t == 1. else 37, forward)
        if (no_hit and not len(gaps)) or not np.isfinite(gaps).all():
            raise ValueError(f"上睫毛边缘姿态 {t} 间距无效")
        row = measured[str(t)] = stats(gaps, no_hit)
        if row['occluded']:
            bounds[t] = offsets(len(opened), ids, gaps, residual=True)
    extra = endpoints(bounds) if bounds else (np.zeros_like(opened), np.zeros_like(closed))
    return extra, dict(poses=measured, samples=sum(r['samples'] for r in measured.values()),
                       predicted_occlusions=sum(r['occluded'] for r in measured.values()),
                       changed_vertices=dict(open=int(np.count_nonzero(extra[0])),
                                             closed=int(np.count_nonzero(extra[1]))))



def solve_file(src,dst):
    with np.load(src,allow_pickle=False) as data:
        n=int(data['count'])
        needed={}
        for j,pose in enumerate(data['poses']):
            ids,gaps=data[f'ids{j}'],data[f'gaps{j}']
            if not len(ids) or ids.min()<0 or ids.max()>=n:
                raise ValueError('Invalid triangle index')
            needed[float(pose)]=offsets(n,ids,gaps,residual=bool(data['residual']))
    opened,closed=endpoints(needed)
    np.savez(dst,opened=opened,closed=closed)

if __name__=='__main__':
    solve_file(*sys.argv[1:])
