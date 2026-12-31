"""Conservative eye-opening repair on derived KKM labels, never on the artwork."""
import math

import numpy as np
from PIL import Image
from scipy import ndimage


EYE, INK = 3, 5  # geometry.PALETTE
REVIEW = "眼区需复核，分区图中的双眼未形成两个清晰区域。请检查眼内分隔线和多余色块后再制作五官。"


def _components(ids):
    labels, count = ndimage.label(ids == EYE, np.ones((3, 3)))
    if count < 2 or count > 4096:  # Don't infer a repair from a noisy image.
        return labels, []
    sizes = np.bincount(labels.ravel())[1:]
    order = np.argsort(-sizes)[:5]
    # A cheap pixel area screen. KKM still runs its independent contour checks.
    limit = sizes[order[1]] / 4
    parts = [int(k + 1) for k in order if sizes[k] > limit]
    if len(parts) == 2:
        boxes = ndimage.find_objects(labels)
        midpoints = [boxes[k-1][1].start + boxes[k-1][1].stop for k in parts]
        if not min(midpoints) < ids.shape[1] <= max(midpoints):
            return labels, []
    return labels, parts


def _bridge(ids, rgb, labels, a, b, rows):
    """Only cross a short ink run well inside both fragments on consecutive rows."""
    top, bottom = rows
    height = bottom - top
    guard = max(4, height // 12)
    span = max(2, math.ceil(max(ids.shape) / 1600))
    candidates = []
    close = 0
    for y in range(top, bottom):
        left = np.flatnonzero(labels[y] == a)
        right = np.flatnonzero(labels[y] == b)
        if not left.size or not right.size:
            continue
        x, end = int(left[-1] + 1), int(right[0])
        gap = end - x
        if 1 <= gap <= 2 * span:
            close += 1
        if not (1 <= gap <= span and top + height // 5 <= y and y + span <= bottom - height // 5):
            continue
        if x < guard or end + guard > ids.shape[1]:
            continue
        band = slice(y, y + span)
        if (np.all(labels[band, x-guard:x] == a) and np.all(labels[band, end:end+guard] == b)
                and np.all(ids[band, x:end] == INK)):
            # Both sides must correspond to the two different prompt colours.
            # Never extrapolate across a lash based solely on line thickness.
            green = rgb[band, :, 1]
            levels = sorted([np.median(green[:, x-guard:x]), np.median(green[:, end:end+guard])])
            if levels[0] <= 212 and levels[1] >= 225:
                candidates.append((gap, abs(2*y + span - top - bottom), x, y))
    if not candidates or close < height * .55:
        return None
    gap, _, x, y = min(candidates)
    return [x, y, gap, span]


def _propose(ids, rgb, labels, parts):
    if len(parts) not in (3, 4):
        return []
    boxes = ndimage.find_objects(labels)
    sides = [[], []]
    for k in parts:
        _, x = boxes[k-1]
        sides[int(x.start + x.stop >= ids.shape[1])].append(k)
    if any(len(side) not in (1, 2) for side in sides):
        return []
    bounds, patches = [], []
    for side in sides:
        side.sort(key=lambda k: boxes[k-1][1].start)
        ys, xs = zip(*(boxes[k-1] for k in side))
        top, bottom = min(y.start for y in ys), max(y.stop for y in ys)
        left, right = xs[0].start, max(x.stop for x in xs)
        h, w = bottom - top, right - left
        if h < 16 or not .7*h <= w <= 4*h:
            return []
        bounds.append((left, right, top, h, w))
        if len(side) == 2:
            overlap = max(y.start for y in ys), min(y.stop for y in ys)
            if overlap[1] - overlap[0] < .65*h:
                return []
            rect = _bridge(ids, rgb, labels, *side, overlap)
            if not rect:
                return []
            patches.append(rect)
    (_, r, t, h, w), (l, _, other_t, other_h, other_w) = bounds
    if (l-r < .35*min(w, other_w) or abs(t-other_t) > .45*min(h, other_h)
            or min(w, other_w) < .7*max(w, other_w) or min(h, other_h) < .7*max(h, other_h)):
        return []
    return patches


def _working_size(ids):
    factor = min(1., 1600 / max(ids.shape))
    if factor == 1.:
        return ids
    size = tuple(round(n * factor) for n in ids.shape[::-1])
    return np.asarray(Image.fromarray(ids).resize(size, Image.Resampling.NEAREST))


def eye_openings(ids, rgb):
    """Return original labels on ambiguity. Never apply just half a proposed repair."""
    labels, parts = _components(ids)
    if len(parts) == 2:
        return ids, None
    patches = _propose(ids, rgb, labels, parts)
    if patches:
        fixed = ids.copy()
        for x, y, w, h in patches:
            fixed[y:y+h, x:x+w] = EYE
        if all(len(_components(v)[1]) == 2 for v in (fixed, _working_size(fixed))):
            pixels = sum(w*h for _, _, w, h in patches)
            return fixed, dict(note=f"眼区已校正，连接眼内细线隔开的区域，共 {pixels} 个像素。", patches=patches)
    return ids, dict(note=REVIEW, patches=[])
