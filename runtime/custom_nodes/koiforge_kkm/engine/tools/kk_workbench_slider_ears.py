"""Prepare and bake the ear artwork for one completed native-slider result."""
from kkm_paths import configured
import argparse
import hashlib
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import distance_transform_edt, gaussian_filter

ROOT=Path(__file__).resolve().parents[1]


def linear(image):
    rgb=np.asarray(image.convert('RGB'),dtype='f')/255
    return np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)


def run_blender(log, script, *args, label='耳部贴图'):
    blender = str(configured('BLENDER_EXE'))
    cmd=[blender,'-b','-t','8','--python-exit-code','1','-P',str(ROOT/'tools'/script),'--',*map(str,args)]
    with log.open('w',encoding='utf8') as stream:
        result=subprocess.run(cmd,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f'{label}阶段失败，日志见 {log}')


def prepare(fit, out, *, draft_source=None):
    out.mkdir()
    source=draft_source if draft_source is not None else fit/'native_textured.blend'
    flags=['--ear-draft'] if draft_source is not None else []
    base=out/'base'
    base.mkdir()
    run_blender(out/'base.log','build_kk_slider_ear_base.py',source,base,*flags)
    with Image.open(fit/'registered_front.png') as image:
        reference=image.convert('RGB').resize((1254,1254))
    contours=[]
    for node in ET.parse(fit/'guides.svg').getroot():
        if node.get('id','').startswith('ears_'):
            xy=np.asarray(re.findall(r'-?\d+(?:\.\d+)?',node.get('d')),float).reshape(-1,2)
            contours.append(xy)
    arrays={'rgb':linear(reference)}
    footprints=sorted(contours,key=lambda xy:xy[:,0].mean())
    valid=len(footprints)==2
    for i,side in enumerate(('negative','positive')):
        mask=Image.new('1',(1254,1254))
        bounds=np.array([[0,0],[1253,1253]])
        if valid:
            xy=footprints[i]
            ImageDraw.Draw(mask).polygon([tuple(v) for v in xy],fill=1)
            bounds=np.array([xy.min(axis=0),xy.max(axis=0)])
        arrays[side+'_bounds']=bounds
        arrays[side+'_distance']=distance_transform_edt(np.asarray(mask)).astype('f')
    np.savez_compressed(out/'reference_ears.npz',**arrays)
    baseline=out/'reference_only'
    baseline.mkdir()
    run_blender(out/'reference.log','build_kk_slider_ear_atlas.py',base/'head_ear_color.blend',baseline,out,*flags)
    canvas=Image.new('RGB',(480,480),(241,239,233))
    with Image.open(baseline/'after_65.png') as image:
        image=image.convert('RGBA')
        canvas.paste(image,(0,0),image)
    if valid:
        (x0,y0),(x1,y1)=arrays['positive_bounds'].astype(int)
        chip=reference.crop((x0-4,y0-4,x1+5,y1+5))
        chip.thumbnail((55,95))
        canvas.paste(chip,(414,7))
    canvas.resize((1024,1024),Image.Resampling.LANCZOS).save(out/'api_reference.png')
    (out/'prepare.json').write_text(json.dumps({'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
        'paired_front_ear_regions':valid}),encoding='utf8')


def bake(fit,out,art):
    record=json.loads((out/'prepare.json').read_text(encoding='utf8'))
    if hashlib.sha256((fit/'native_textured.blend').read_bytes()).hexdigest()!=record['source_sha256']:
        raise ValueError('耳部上游模型指纹已变化')
    selected=out/'reference_only'
    if art:
        selected=out/'api_baked'
        selected.mkdir()
        with Image.open(art) as image:
            if image.width!=image.height or image.width<480:
                raise ValueError('侧耳补绘需要保持方形构图')
            inferred=linear(image.resize((480,480),Image.Resampling.LANCZOS))
        with Image.open(out/'api_reference.png') as image:
            baseline=linear(image.resize((480,480),Image.Resampling.LANCZOS))
        delta=np.clip(gaussian_filter(inferred-baseline,(.45,.45,0)),-.24,.18)
        np.savez_compressed(selected/'api_side_colors.npz',delta=delta)
        run_blender(out/'api_bake.log','build_kk_slider_ear_atlas.py',out/'base/head_ear_color.blend',selected,out)
    report=json.loads((selected/'checks.json').read_text(encoding='utf8'))
    colour_review=[side for side,entry in report.get('colour_match',{}).items()
                   if entry['status']!='matched' or entry['distance_after']>.10]
    comparison=Image.new('RGB',(720,1080),'#f3f0ed')
    draw=ImageDraw.Draw(comparison)
    font=ImageFont.truetype('msyh.ttc',20)
    baseline=out/('reference_only' if art else 'base')
    for row,angle in enumerate((0,35,65)):
        for col,(folder,prefix,label) in enumerate([(baseline,'after' if art else 'before','补绘前'),
                                                   (selected,'after','工作台 API 补绘' if art else '原图混合')]):
            x,y=col*360,row*360
            with Image.open(folder/f'{prefix}_{angle}.png') as image:
                crop=image.convert('RGBA').crop((75,75,400,400))
            comparison.paste(crop,(x+17,y+30),crop)
            draw.text((x+12,y+4),f'{angle}° · {label}',font=font,fill='#252525')
    comparison.save(out/'comparison.jpg',quality=94)
    report.update(record,model=selected.relative_to(fit).as_posix()+'/head_ear_textured.blend',
                  api_art_sha256=hashlib.sha256(art.read_bytes()).hexdigest() if art else None,
                  colour_review_sides=colour_review)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('mode',choices=['prepare','bake'])
    cli.add_argument('fit',type=Path)
    cli.add_argument('--art',type=Path)
    args=cli.parse_args()
    fit=args.fit.resolve()
    out=fit/'ear_finish'
    if args.mode=='prepare':
        prepare(fit,out)
    else:
        bake(fit,out,args.art)


if __name__=='__main__':
    main()
