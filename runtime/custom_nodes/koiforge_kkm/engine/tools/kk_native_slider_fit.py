"""Fit the reference with bounded stock KK bone tracks and bake the resulting skinning."""
import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from kk_neutral_template import MOUTH, kk


def world_matrices(trs, parents):
    matrices = np.repeat(np.eye(4)[None], len(trs), axis=0)
    matrices[:, :3, :3] = Rotation.from_euler('zxy', trs[:, [5, 3, 4]], degrees=True).as_matrix() * trs[:, None, 6:]
    matrices[:, :3, 3] = trs[:, :3]
    for i, parent in enumerate(parents):
        if parent >= 0:
            matrices[i] = matrices[parent] @ matrices[i]
    return matrices


def topology(faces):
    return sorted(map(tuple, np.sort(faces, axis=1)))


class StockSliders:
    def __init__(self, directory, records, ears):
        self.metadata = json.loads((directory / 'source.json').read_text(encoding='utf8'))
        with np.load(directory / 'native.npz') as archive:
            arrays = dict(archive)
        self.rest = arrays['rest']
        self.parents = arrays['parents']
        self.bind = world_matrices(self.rest, self.parents)
        self.inverse_bind = np.linalg.inv(self.bind)
        entries = []
        for slider, name, *mask in self.metadata['rows']:
            idx = int(slider)
            # A front reference constrains silhouette and placement. Depth,
            # independent lip relief, ear roll/yaw and the legacy chin stay fixed.
            if idx in {1, 4, 6, 7, *range(8, 14), 15, 17, 32, 38, 40, 43, 44, 45, 48, 49} or (idx >= 47 and not ears):
                continue
            indexes = [i for i, n in enumerate(self.metadata['names']) if n == name]
            if not indexes:
                continue
            track = arrays['track_' + name]
            parameter = (track[:, 0] - track[0, 0]) / (track[-1, 0] - track[0, 0])
            for axis, flag in enumerate(mask):
                if flag != '1' or (idx in {19, 39, 41} and axis == 2):
                    continue
                values = track[:, axis + 1]
                if axis in range(3, 6):
                    values = np.rad2deg(np.unwrap(np.deg2rad(values)))
                if np.ptp(values) > 1e-7:
                    entries.extend((idx, bone, axis, parameter, values) for bone in indexes)
        self.ids = sorted({item[0] for item in entries})
        self.fields, self.default = [], []
        grid = np.linspace(0, 1, 101)
        for param in self.ids:
            channels = [entry[1:] for entry in entries if entry[0] == param]
            errors = np.zeros(len(grid))
            for bone, axis, t, v in channels:
                rest_value = self.rest[bone, axis]
                if axis in range(3, 6):
                    rest_value += 360 * round((v.mean() - rest_value) / 360)
                errors += ((np.interp(grid, t, v) - rest_value) / np.ptp(v)) ** 2
            base = grid[errors.argmin()]
            self.default.append(base)
            self.fields.append([(bone, axis, t, v, np.interp(base, t, v)) for bone, axis, t, v in channels])
        self.default = np.asarray(self.default)
        self.parts = {}
        for name, record in records.items():
            native = arrays[name + '_positions']
            if len(native) != len(record['pos']) or topology(arrays[name + '_faces']) != topology(record['faces']):
                raise ValueError(f'原生滑条蒙皮与模板顶点拓扑不一致：{name}')
            world = self.bind[self.metadata['parts'][name]]
            local = self.inverse_bind[self.metadata['parts'][name]]
            template = record['pos']
            conversion = np.eye(4)
            design = np.column_stack((native, np.ones(len(native))))
            conversion[:3] = np.linalg.lstsq(design, template, rcond=None)[0].T
            if abs(np.linalg.det(conversion)) < 1e-5:
                raise ValueError(f'KK 部件坐标配准退化：{name}')
            weights = arrays[name + '_weights']
            self.parts[name] = (world, local, conversion, np.linalg.inv(conversion),
                                arrays[name + '_bones'], weights / weights.sum(axis=1, keepdims=True),
                                np.column_stack((template, np.ones(len(template)))))

    def evaluate(self, values):
        trs = self.rest.copy()
        for val, rows in zip(values, self.fields):
            for bone, axis, t, v, base in rows:
                trs[bone, axis] += np.interp(val, t, v) - base
        return world_matrices(trs, self.parents) @ self.inverse_bind

    def deform(self, bones, name, ids=None):
        world, local, conversion, inverse, bindings, weights, points = self.parts[name]
        if ids is not None:
            bindings, weights, points = bindings[ids], weights[ids], points[ids]
        moved_bones = (conversion @ local @ bones @ world @ inverse)
        matrices = np.einsum('ij,ijab->iab', weights, moved_bones[bindings])
        p = np.einsum('iab,ib->ia', matrices, points)[:, :3]
        # Keep exact stored coordinates on points with no moved bone influence.
        active = np.max(np.abs(matrices - np.eye(4)), axis=(1, 2)) > 1e-9
        p[~active] = points[~active, :3]
        return p, matrices[:, :3, :3]


def fit_native_sliders(directory: Path, records, seam, pairs, source, target, cap, legacy_field, check_geometry):
    from fit_kk_neutral import smoothstep, visible_span
    slider = StockSliders(directory, records, bool(target['ears'].any()))
    face = records['cf_O_face']['pos']
    skin_uv = kk.project(face)
    anchor_groups = {'face': ('cf_O_face', 1.), 'eyes': ('cf_O_face', 1.55),
                     'brows': ('cf_O_mayuge', 1.15), 'mouth': ('cf_O_face', 1.55),
                     'nose': ('cf_O_face', 1.25), 'ears': ('cf_O_face', .8)}
    samples = {}
    base_pose = slider.evaluate(slider.default)
    lower = visible_span(source['skin'], 1)[1]
    mouth_anchors = [(a, b) for tag, a, b in pairs if tag == 'mouth']
    mouth_row = mouth_anchors[1][0][1]
    chin_weight = smoothstep((skin_uv[:, 1] - mouth_row - .18 * (lower - mouth_row)) /
                             (.32 * (lower - mouth_row)))
    old_chin = legacy_field(face)
    seam_distance = cKDTree(seam).query(face)[0]
    seam_weight = smoothstep((seam_distance - .001) / .012)
    for tag, (part, importance) in anchor_groups.items():
        selected = [(a, b) for kind, a, b in pairs if tag == kind]
        if not selected:
            continue
        a, b = np.moveaxis(np.asarray(selected), 1, 0)
        pos = records[part]['pos']
        uv = kk.project(pos)
        distance, ids = cKDTree(uv).query(a, k=3)
        valid = distance[:, 0] < 35
        if part == 'cf_O_face':
            valid &= chin_weight[ids[:, 0]] < .85
        if not valid.any():
            continue
        ids, distance, a, b = ids[valid], distance[valid], a[valid], b[valid]
        interpolation = 1 / np.maximum(distance, 1)
        interpolation /= interpolation.sum(axis=1, keepdims=True)
        rest, _ = slider.deform(base_pose, part, ids.ravel())
        samples[tag] = (part, importance, ids, interpolation, a, b, rest)

    def residual(values, regularize=True):
        bones = slider.evaluate(values)
        result = {}
        for tag, (part, importance, ids, interpolation, a, b, rest) in samples.items():
            p, _ = slider.deform(bones, part, ids.ravel())
            delta = (kk.project(p) - kk.project(rest)).reshape(len(ids), 3, 2)
            error = a + np.einsum('ij,ijk->ik', interpolation, delta) - b
            result[tag] = error * importance
        if regularize:
            return np.concatenate([v.ravel() for v in result.values()] + [8 * (values - slider.default)])
        return {tag: float(np.mean(np.linalg.norm(v / samples[tag][1], axis=1))) for tag, v in result.items()}

    solution = least_squares(residual, slider.default, bounds=(0, 1), max_nfev=65, diff_step=.001)
    originals = {name: record['pos'] for name, record in records.items()}
    for strength in (1., .8, .6, .4, .2, 0.):
        settings = slider.default + strength * (solution.x - slider.default)
        bones = slider.evaluate(settings)
        linear = {}
        for name in records:
            points, matrices = slider.deform(bones, name)
            if name == 'cf_O_face':
                points = face + (points - face) * seam_weight[:, None]
                points = points + (old_chin - points) * chin_weight[:, None]
                points[chin_weight == 1] = old_chin[chin_weight == 1]
                points[seam_distance < 1e-7] = face[seam_distance < 1e-7]
                matrices = np.eye(3) + (matrices - np.eye(3)) * (seam_weight * (1 - chin_weight))[:, None, None]
            records[name]['pos'] = points
            linear[name] = matrices
        geometry = check_geometry(records, originals, tuple(records))
        if all(not item['normals_turned_over_90deg'] and item['minimum_area_ratio'] >= .01 for item in geometry.values()):
            break
    else:
        raise ValueError('原生滑条与固定下巴组合未通过几何检查')
    shift = records['cf_O_face']['pos'] - face
    distances, ids = cKDTree(face).query(cap)
    rim_count = int(np.count_nonzero(distances < 1e-7))
    rings, remainder = divmod(len(cap) - 1, rim_count)
    if remainder or not np.all(distances[:rim_count] < 1e-7):
        raise ValueError('颅顶补片的原生环结构不一致')
    rim_shift = shift[ids[:rim_count]]
    mean_shift = rim_shift.mean(axis=0)
    taper = (1 - np.arange(rings) / rings) ** 2
    crown = cap + np.vstack(((mean_shift + taper[:, None, None] * (rim_shift - mean_shift)).reshape(-1, 3), mean_shift))
    crown[:rim_count] = records['cf_O_face']['pos'][ids[:rim_count]]
    report = dict(method='stock KK bone tracks, bounded landmark fit and linear blend skinning',
                  source_sha256=slider.metadata['sha256'], slider_values=dict(zip(slider.ids, settings.tolist())),
                  rest_values=dict(zip(slider.ids, slider.default.tolist())),
                  at_limit=[i for i, v in zip(slider.ids, settings) if min(v, 1-v) < .002],
                  native_strength=strength, anchor_mean_before_px=residual(slider.default, False),
                  anchor_mean_after_px=residual(settings, False),
                  mouth_reference_width_px=float(np.ptp([b[0] for _, b in mouth_anchors])),
                  mouth_fitted_corner_width_px=float(np.ptp(kk.project(records['cf_O_face']['pos'][MOUTH])[:, 0])),
                  chin_core_legacy_vertices=int((chin_weight == 1).sum()),
                  mouth_depth_compensation=False,
                  side_depth='explicit depth controls kept at rest; coupled stock skinning can change depth',
                  visual='pending')
    return crown, linear, report
