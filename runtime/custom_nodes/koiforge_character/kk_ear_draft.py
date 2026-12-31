"""Create the 65-degree ear reference from two images. Never publish a head."""
import argparse
from kkm_paths import configured
import os
from pathlib import Path
import time

from PIL import Image
from fit_kk_neutral import fit_geometry
from kk_input_preflight import prepare as preflight
from kk_neutral_template import ROOT, digest, template, write
from kk_texture_flow import execute, read
from kk_workbench_slider_ears import prepare as prepare_ear


def build(front, regions, out):
    start = last = time.perf_counter()
    seconds = {}

    def mark(key):
        nonlocal last
        now = time.perf_counter()
        seconds[key] = round(now-last, 3)
        last = now

    out.mkdir()
    check = preflight(front, regions, out/'preflight')
    mask = Path(check['output_regions'])
    mark('preflight')
    args = argparse.Namespace(front=front, regions=mask, guides_only=False, fit_method='native-sliders')
    fit_geometry(args, template(ROOT/'cache/kk_neutral_template_v01'), out)
    mark('fit')
    skin = out/'skin'
    skin.mkdir()
    inputs = out/'inputs'
    inputs.mkdir()
    for src, name in [(front, 'front.png'), (mask, 'regions.png')]:
        with Image.open(src) as image:
            image.convert('RGB').save(inputs/name)
    model = out/'kk_photo01_neutral.blend'
    env = dict(os.environ, STB_KK_EAR_DRAFT='1', KK_PMX_EXPORT=str(configured('KK_PMX_EXPORT')), STB_PHOTO01_OUTPUT=str(out),
               STB_KK_FIT_DIR=str(out), STB_KK_SKIN_OUT=str(skin),
               STB_KK_SKIN_SOURCE=str(model), STB_KK_SKIN_REFERENCE_DIR=str(inputs),
               STB_KK_APPEARANCE='preserve')
    env.pop('STB_KK_AI_ART', None)
    execute(out, 'build_kk_photo01_face.py', blend=True, env=env)
    if set(read(out/'reload.json')) != {'cf_O_face'}:
        raise ValueError('侧耳底稿网格范围不正确')
    mark('face')
    execute(out, 'prepare_kk_texture_skin.py', env=env)
    execute(out, 'prepare_kk_texture_domains.py', env=env)
    execute(out, 'build_kk_texture_skin.py', blend=True, env=env)
    (skin/'head_textured.blend').rename(skin/'projected.blend')
    (skin/'checks.json').rename(skin/'projection_checks.json')
    env['STB_KK_SKIN_SOURCE'] = str(skin/'projected.blend')
    execute(out, 'build_kk_preserved_skin.py', blend=True, env=env)
    mark('skin')
    cheek = out/'cheek'
    execute(out, 'build_kk_slider_cheek_transition.py',
            (skin/'head_textured.blend', out, cheek), blend=True, env=env)
    mark('cheek')
    ear = out/'ear_finish'
    source = cheek/'head_cheek_uv_transition.blend'
    prepare_ear(out, ear, draft_source=source)
    mark('ear')
    ref = ear/'api_reference.png'
    with Image.open(ref) as image:
        if image.size != (1024,1024) or image.format != 'PNG':
            raise ValueError('侧耳参考图格式错误')
        image.verify()
    if (digest(front) != check['source_front_sha256'] or digest(regions) != check['source_regions_sha256']
            or digest(source) != read(ear/'prepare.json')['source_sha256']):
        raise ValueError('侧耳底稿上游已变化')
    write(out/'ear_draft.json', dict(version=1, visual='pending', angle=65, seconds=seconds,
          totalSeconds=round(time.perf_counter()-start, 3), reference=digest(ref),
          inputs=dict(front=digest(front), regions=digest(regions)),
          ear=read(ear/'reference_only/checks.json'), base=read(ear/'base/checks.json')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('front', 'regions', 'out'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    build(args.front.resolve(), args.regions.resolve(), args.out.resolve())
