"""Prepare eye crops and isolate AI lower-eyelid colours for native KK UV baking."""
import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter1d

from kk_workbench_slider_ears import run_blender


SIDES = ('image_left', 'image_right')


def fingerprint(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def crop_eyes(fit, out):
    out.mkdir(exist_ok=True)
    reference = Image.open(fit / 'registered_front.png').convert('RGB')
    eyes = sorted(
        [np.asarray(re.findall(r'-?\d+(?:\.\d+)?', node.get('d')), float).reshape(-1, 2)
         for node in ET.parse(fit / 'guides.svg').getroot() if node.get('id', '').startswith('eyes_')],
        key=lambda points: points[:, 0].mean(),
    )
    if len(eyes) != 2:
        raise ValueError('缺少两侧配准眼裂轮廓')
    bounds = {}
    for side, points in zip(SIDES, eyes):
        lo, top = map(int, np.floor(points.min(axis=0)))
        hi, bottom = map(int, np.ceil(points.max(axis=0)))
        width, height = hi - lo, bottom - top
        if min(width, height) < 12:
            raise ValueError(f'{side} 眼裂轮廓过小')
        margin = max(8, round(.10 * width))
        box = (max(0, lo - margin), max(0, bottom - round(.47 * height)),
               min(reference.width, hi + margin), min(reference.height, bottom + round(.33 * height)))
        chip = reference.crop(box)
        chip.resize((chip.width * 8, chip.height * 8), Image.Resampling.LANCZOS).save(out / f'{side}.png')
        bounds[side] = {'box': box, 'contour': points.tolist()}
    return {'reference_size': reference.size, 'eyes': bounds}


def draft(front, regions, out):
    from fit_kk_neutral import fit_geometry
    from kk_input_preflight import prepare as preflight
    from kk_neutral_template import ROOT, template, write

    out.mkdir()
    check = preflight(front, regions, out / 'preflight')
    args = argparse.Namespace(front=front, regions=Path(check['output_regions']),
                              guides_only=True, fit_method='native-sliders')
    fit_geometry(args, template(ROOT / 'cache/kk_neutral_template_v01'), out)
    record = crop_eyes(out, out)
    record['inputs'] = {'front': check['source_front_sha256'], 'regions': check['source_regions_sha256']}
    record['crops'] = [fingerprint(out / f'{side}.png') for side in SIDES]
    write(out / 'eyelid_draft.json', record)


def prepare(fit, out, source):
    record = dict(crop_eyes(fit, out), source_sha256=fingerprint(source))
    (out / 'prepare.json').write_text(json.dumps(record), encoding='utf8')


def isolate(art, skin, image, entry, model, scale):
    x0, y0, x1, y1 = entry['box']
    if abs(image.width / image.height / ((x1 - x0) / (y1 - y0)) - 1) > .03:
        raise ValueError('下眼睑 API 裁片宽高比偏离参考')
    patch = np.asarray(image.convert('RGB').resize(((x1 - x0) * scale, (y1 - y0) * scale),
                                                  Image.Resampling.LANCZOS), np.float32)
    reference = np.zeros(model.shape, np.uint8)
    cv2.fillPoly(reference, [np.rint(entry['contour']).astype(np.int32)], 1)
    cols = np.arange(x0, x1)
    valid = (reference[:, cols].sum(0) > 8) & (model[:, cols].sum(0) > 8)
    cols = cols[valid]
    if len(cols) < 20:
        raise ValueError('参考与模型下眼缘覆盖不足')
    src, dst = [gaussian_filter1d(np.max(np.where(mask[:, cols], np.arange(mask.shape[0])[:, None], -1),
                                          axis=0).astype(float), 2)
                for mask in (reference, model)]
    if np.percentile(np.abs(src - dst), 90) > 24:
        raise ValueError('参考与模型下眼缘距离过大')
    # Restrict the sample to the central lower rim, away from the iris and eye corners.
    width = cols[-1] - cols[0]
    start, end = cols[0] + .29 * width, cols[0] + .71 * width
    px = np.arange(round(start * scale), round(end * scale))
    x = px / scale
    r_src, r_dst = (np.interp(x, cols, row) for row in (src, dst))
    border = np.clip(np.minimum(x - start, end - x) / max(4, .064 * width), 0, 1)
    falloff = max(9, min(19, .16 * width))
    offset = np.arange(1, round(falloff * scale))[:, None] / scale
    py = np.rint((r_dst + offset) * scale).astype(int)
    sample = np.clip(np.rint((r_src + offset + 2 - y0) * scale).astype(int), 0, len(patch) - 1)
    local = np.clip(np.rint((r_src + falloff + 4 - y0) * scale).astype(int), 0, len(patch) - 1)
    chip_x = px - x0 * scale
    pigment = patch[sample, chip_x]
    delta = pigment - patch[local, chip_x]
    bg_y = np.minimum(np.rint((r_dst + falloff + 4) * scale).astype(int), skin.shape[0] - 1)
    valid_colour = (pigment[:, :, 0] >= 165) & (pigment[:, :, 2] <= pigment[:, :, 0] + 3)
    delta = np.clip(delta, -60, 0)
    opacity = np.clip((np.max(-delta, axis=2) - 3) / 65, 0, .88)
    alpha = opacity * border * np.clip((falloff - offset) / 7, 0, 1) * valid_colour
    colour = np.clip(skin[bg_y, px] + delta / np.maximum(opacity[:, :, None], .15), 0, 255)
    art[py, px, :3] = np.rint(colour).astype(np.uint8)
    art[py, px, 3] = np.rint(alpha * 255).astype(np.uint8)
    count = int(np.count_nonzero(alpha > .08))
    if count < 20:
        raise ValueError('下眼睑 API 图像没有可提取的下眼线颜色')
    return {'art_texels': count, 'median_rim_shift_px': float(np.median(dst - src))}


def bake(fit, out, source, images):
    record = json.loads((out / 'prepare.json').read_text(encoding='utf8'))
    if fingerprint(source) != record['source_sha256']:
        raise ValueError('下眼睑上游模型已变化')
    run_blender(out / 'sample.log', 'build_kk_slider_eyelids.py', 'sample', source, fit, out, label='下眼睑贴图')
    shape = tuple(record['reference_size'])
    with Image.open(out / 'base_skin.png') as image:
        skin = np.array(image.convert('RGB').resize(tuple(dim * 2 for dim in shape), Image.Resampling.LANCZOS))
    art = np.zeros((*skin.shape[:2], 4), np.uint8)
    checks = {}
    with np.load(out / 'rim.npz') as rims:
        for side, file in zip(SIDES, images):
            with Image.open(file) as image:
                checks[side] = isolate(art, skin, image, record['eyes'][side], rims[side], 2)
                checks[side]['generated_size'] = image.size
            checks[side]['input_sha256'] = fingerprint(file)
    Image.fromarray(art).save(out / 'lower_eyelid_art.png')
    run_blender(out / 'apply.log', 'build_kk_slider_eyelids.py', 'apply', source, fit, out, label='下眼睑贴图')
    preview = Image.new('RGB', (640, 740), '#f6f0ed')
    draw = ImageDraw.Draw(preview)
    font = ImageFont.truetype('msyh.ttc', 18)
    for i, (pose, label) in enumerate([('open', '睁眼'), ('closed', '闭眼')]):
        with Image.open(out / f'{pose}.png') as rendered:
            image = rendered.convert('RGBA')
            preview.paste(image, (0, 370 * i + 28), image)
        draw.text((12, 370 * i + 3), label, fill='black', font=font)
    preview.save(out / 'preview.jpg', quality=94)
    baked = json.loads((out / 'uv_checks.json').read_text(encoding='utf8'))
    record.update(model='eyelid_finish/head_lower_eyelids.blend', sides=checks,
                  uv_bake=baked, visual='pending')
    (out / 'report.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    commands = cli.add_subparsers(dest='mode', required=True)
    local = commands.add_parser('draft')
    local.add_argument('front', type=Path)
    local.add_argument('regions', type=Path)
    local.add_argument('out', type=Path)
    for mode in ('prepare', 'bake'):
        command = commands.add_parser(mode)
        command.add_argument('fit', type=Path)
        command.add_argument('out', type=Path)
        command.add_argument('source', type=Path)
        if mode == 'bake':
            command.add_argument('images', type=Path, nargs=len(SIDES))
    args = cli.parse_args()
    if args.mode == 'draft':
        draft(args.front, args.regions, args.out)
    elif args.mode == 'prepare':
        prepare(args.fit, args.out, args.source)
    else:
        bake(args.fit, args.out, args.source, args.images)
