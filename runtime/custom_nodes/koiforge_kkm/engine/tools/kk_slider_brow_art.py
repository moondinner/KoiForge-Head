"""Prepare character eyebrow art and the local Maker slider correction."""
import json
import re
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from PIL import Image
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

from kk_native_slider_fit import StockSliders
from kk_neutral_template import kk


def prepare_brows(fit, stage):
    name = 'cf_O_mayuge'
    report = json.loads((fit / 'fit_report.json').read_text(encoding='utf8'))
    anchors = np.asarray([(a, b) for tag, a, b in report['anchors'] if tag == 'brows'])
    if not anchors.size:
        raise ValueError('原生调参拟合缺少眉毛锚点')
    source, target = np.moveaxis(anchors, 1, 0)
    records, _ = kk.meshes()
    record = records[name]
    sliders = StockSliders(fit / 'native_sliders', {name: record}, False)
    values = np.array([report['native_sliders']['slider_values'].get(str(i), v)
                       for i, v in zip(sliders.ids, sliders.default)])
    chosen = [sliders.ids.index(i) for i in range(19, 24)]
    initial = values[chosen]
    projected = kk.project(record['pos'])
    distances, indices = cKDTree(projected).query(source, k=4)
    weights = 1 / np.maximum(distances, 1.5)
    weights /= weights.sum(axis=1, keepdims=True)

    def deform(parameters):
        current = values.copy()
        current[chosen] = parameters
        return sliders.deform(sliders.evaluate(current), name)

    def residual(parameters):
        points, _ = deform(parameters)
        shifts = (kk.project(points) - projected)[indices]
        return (source + np.einsum('ij,ijk->ik', weights, shifts) - target).ravel()

    solution = least_squares(residual, initial, bounds=(0, 1), diff_step=.005, max_nfev=100)
    old_points, old_matrices = deform(initial)
    new_points, new_matrices = deform(solution.x)
    np.savez_compressed(stage / 'brow_transform.npz', old=old_points, new=new_points,
                        linear=new_matrices @ np.linalg.inv(old_matrices))
    with Image.open(fit / 'registered_front.png') as image:
        photo = np.asarray(image.convert('RGB'))
    height, width = photo.shape[:2]
    art = np.zeros((height, width, 4), np.uint8)
    for node in ET.parse(fit / 'guides.svg').getroot():
        if not node.get('id', '').startswith('brows_'):
            continue
        coords = np.asarray(re.findall(r'-?\d+(?:\.\d+)?', node.get('d')), float).reshape(-1, 2)
        region = np.zeros((height, width), np.uint8)
        cv2.fillPoly(region, [coords.round().astype(np.int32)], 1)
        x, y, w, h = cv2.boundingRect(region)
        xl, xr = max(0, x - 35), min(width, x + w + 35)
        yl, yr = max(0, y - 9), min(height, y + h + 9)
        patch = photo[yl:yr, xl:xr].astype(float)
        skin = np.median(np.concatenate((patch[:3], patch[-3:]), axis=0), axis=0)
        contrast = skin[None, :, 2] - patch[:, :, 2] - .35 * (skin[None, :, 0] - patch[:, :, 0])
        rows = np.arange(yl, yr)[:, None]
        allowed = abs(rows - (y + (h - 1) / 2)) <= max(8, h * .72)
        alpha = np.maximum(np.clip((contrast - 6) / 22, 0, 1) * allowed,
                           .82 * region[yl:yr, xl:xr])
        art[yl:yr, xl:xr, :3] = patch.astype(np.uint8)
        art[yl:yr, xl:xr, 3] = (alpha * 255).round().astype(np.uint8)
    box = Image.fromarray(art[:, :, 3]).getbbox()
    if box is None:
        raise ValueError('配准导线缺少可烘焙眉毛区域')
    left, top, right, bottom = box
    box = (max(0, left - 4), max(0, top - 4), min(width, right + 4), min(height, bottom + 4))
    image = Image.fromarray(art).crop(box)
    image.resize((image.width * 3, image.height * 3), Image.Resampling.LANCZOS).save(stage / 'brows_art.png')
    (stage / 'art.json').write_text(json.dumps({'artwork': {'brows': {
        'origin_px': box[:2], 'sample_scale': 3}}}), encoding='utf8')
    return {'before': dict(zip(range(19, 24), initial.tolist())),
            'after': dict(zip(range(19, 24), solution.x.tolist())),
            'anchor_rms_px_before': float(np.sqrt(np.mean(residual(initial)**2))),
            'anchor_rms_px_after': float(np.sqrt(np.mean(residual(solution.x)**2)))}
