"""Read two complete irises and anchor their artwork to the source eyes."""
import cv2
import numpy as np
from PIL import Image

from kk_iris_measure import fit_source_arc, iris_colour_region


def read_pair(path, source_size):
    rgb = np.asarray(Image.open(path).convert('RGB'))
    if rgb.shape[1::-1] != source_size:
        raise ValueError('双眼虹膜图必须使用原图坐标和画幅')
    height, width = rgb.shape[:2]
    count, _, stats, _ = cv2.connectedComponentsWithStats((rgb.min(axis=2) < 190).astype('uint8'))
    candidates = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= max(32, width*height*.0005)]
    if len(candidates) != 2:
        raise ValueError('双眼虹膜图必须包含两个独立的完整虹膜，请检查是否残留眼睑、皮肤或缺少一只虹膜')
    pair = []
    for i in sorted(candidates, key=lambda index: stats[index, cv2.CC_STAT_LEFT]):
        x, y, w, h, area = stats[i]
        if min(w, h) < 12 or not .50 <= h/w <= 2.3 or not .60 <= area/(w*h) <= .91:
            raise ValueError('双眼虹膜轮廓不完整或形状异常，请复核校准图')
        center = np.array([(w-1)/2, (h-1)/2])
        pair.append((rgb[y:y+h, x:x+w], np.array([x, y])+center))
    if pair[1][1][0]-pair[0][1][0] < max(item[0].shape[1] for item in pair):
        raise ValueError('两只虹膜在校准图中重叠或间距过小')
    return pair


def place_eye(photo, eye, item, registration, artwork_path, *, sclera=None):
    artwork, generated_center = item
    height, width = artwork.shape[:2]
    region, segmentation = iris_colour_region(photo, eye)
    fitted, checks = fit_source_arc(photo, region, eye, sclera=sclera, use_aperture=True)
    M = np.vstack([registration['source_to_camera'], [0, 0, 1]])
    source_center = np.linalg.solve(M, np.r_[fitted[:2], 1])[:2]
    radii = fitted[2:]/registration['source_scale']
    Image.fromarray(artwork).save(artwork_path)
    return {'center':source_center.tolist(), 'radii':radii.tolist()}, {
        'center_source':'source_visible_arc', 'width_source':'source_visible_arc', 'height_source':'source_visible_arc',
        'generated_center_source_px':generated_center.tolist(),
        'generated_size_source_px':[width, height],
        'source_center_px':source_center.tolist(), 'source_diameter_px':(2*radii).tolist(),
        'center_correction_source_px':(source_center-generated_center).tolist(),
        'visible_arc_checks':checks, 'segmentation':segmentation, 'visual':'pending',
    }
