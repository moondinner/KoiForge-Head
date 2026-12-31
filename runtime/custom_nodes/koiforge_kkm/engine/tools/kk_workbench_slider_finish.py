"""Texture and preview the current native slider fit without replaying the continuous fit."""
from kkm_paths import configured
import argparse
import json
import os
import shutil
import subprocess
import sys
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from kk_workbench_finish import prepare_character_iris
from kk_iris_appearance_review import review_frontal_iris
from kk_slider_brow_art import prepare_brows


ROOT=Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def even_forehead_tone(skin, guides):
    """Remove low-frequency lateral lighting from the projected upper skin."""
    def points(prefix):
        return np.concatenate([
            np.asarray(re.findall(r'-?\d+(?:\.\d+)?', node.get('d')),float).reshape(-1,2)
            for node in guides if node.get('id','').startswith(prefix)
        ])

    eyes=points('eyes_')
    center=eyes[:,0].mean()
    width=np.ptp(eyes[:,0])
    y,x=np.ogrid[:skin.shape[0],:skin.shape[1]]

    def smooth(value):
        value=np.clip(value,0,1)
        return value*value*(3-2*value)

    lateral=smooth((abs(x-center)-.12*width)/(.28*width))
    upper=1-smooth((y-np.median(eyes[:,1]))/(.25*width))
    weight=lateral*upper
    # Fade away from the eye and brow contours before changing the skin tint.
    feature_mask=np.zeros(skin.shape[:2],np.uint8)
    for node in guides:
        if node.get('id','').startswith(('brows_','eyes_')):
            contour=np.asarray(re.findall(r'-?\d+(?:\.\d+)?',node.get('d')),float).reshape(-1,2)
            cv2.fillPoly(feature_mask,[contour.round().astype('int32')],1)
    distance=cv2.distanceTransform(1-feature_mask,cv2.DIST_L2,5)
    weight*=smooth((distance-7)/19)
    low=cv2.GaussianBlur(skin.astype('float32'),(0,0),max(5,.055*width))
    middle=np.abs(np.arange(skin.shape[1])-center)<.10*width
    neutral=np.median(low[:,middle,:],axis=1)[:,None,:]
    delta=np.clip(neutral-low,-40,40)
    return np.clip(np.rint(skin+delta*weight[...,None]),0,255).astype('uint8')


def prepare_lip_art(fit, skin_path, out):
    with Image.open(fit/'registered_front.png') as image:
        reference=np.asarray(image.convert('RGB'))
    with Image.open(skin_path) as image:
        skin=np.asarray(image.convert('RGB'))
    if skin.shape!=reference.shape:
        raise ValueError('唇色与皮肤底图的配准画布不一致')
    mask=np.zeros(reference.shape[:2],np.uint8)
    guides=ET.parse(fit/'guides.svg').getroot()
    for node in guides:
        if node.get('id','').startswith('mouth_'):
            xy=np.asarray(re.findall(r'-?\d+(?:\.\d+)?',node.get('d')),float).reshape(-1,2)
            cv2.fillPoly(mask,[xy.round().astype('i')],1)
    ys,xs=np.where(mask)
    if len(xs)==0:
        raise ValueError('当前配准缺少唇缝分区')
    remove=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(23,21)))
    clean=cv2.inpaint(skin,255*remove,6,cv2.INPAINT_TELEA)
    assert np.array_equal(clean[remove==0],skin[remove==0])
    balanced=even_forehead_tone(clean,guides)
    Image.fromarray(balanced).save(out/'skin_lip_clean.png')
    ramp=[]
    for x in np.linspace(xs.min(),xs.max(),65):
        local=abs(xs-x)<=3
        row=round(np.median(ys[local] if local.any() else ys))
        col=round(x)
        pixels=reference[max(0,row-3):row+4,max(0,col-2):col+3].reshape(-1,3)/255
        ramp.append(pixels[np.argsort(pixels.mean(axis=1))[:5]].mean(axis=0))
    rgb=np.asarray(ramp)
    rgb=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
    np.savez_compressed(out/'lip_colors.npz',rgb=rgb)
    return dict(cleaned_skin_pixels=int(remove.sum()),lip_cleanup_other_pixels_exact=True,
                forehead_tone_pixels=int(np.any(balanced!=clean,axis=2).sum()))


def finish_mouth(candidate, fit, out, texture, run):
    width=out/'mouth_width'
    width.mkdir()
    run('build_kk_slider_mouth_width.py',candidate,fit,width,blend=True)
    width_report=read(width/'checks.json')
    if width_report['status']=='applied':
        candidate=width/'head_mouth_width.blend'
    lip=out/'lip_overlay'
    lip.mkdir()
    source_checks=prepare_lip_art(fit,texture/'skin/face_diffuse.png',lip)
    run('build_kk_slider_lip_overlay.py',candidate,lip,blend=True)
    sheet=Image.new('RGB',(750,300),'#f6f3ef')
    draw=ImageDraw.Draw(sheet)
    font=ImageFont.truetype('msyh.ttc',18)
    for i,(name,label) in enumerate([('closed','闭口正面'),('half','半开 35°'),('open','全开 35°')]):
        with Image.open(lip/f'after_{name}.png') as source:
            crop=source.convert('RGBA').crop((100,140,380,420)).resize((250,250),Image.Resampling.LANCZOS)
        sheet.paste(crop,(250*i,32),crop)
        draw.text((250*i+10,5),label,font=font,fill='black')
    sheet.save(fit/'native_mouth_preview.jpg',quality=94)
    return lip/'head_lip_overlay.blend',dict(width=width_report,lip_overlay=read(lip/'checks.json'),skin=source_checks)


# Budgets are per eye at the fixed frontal review resolution. Structural checks
# and the independent 0.85 UV rejection in Blender never depend on this mode.
EYE_MODES = {
    'relaxed': (1, 24, .72, .08, .30),
    'standard': (2, 12, .80, .05, .20),
    'strict': (3, 0, .88, .03, .12),
}


def review_eye_fit(candidate,fit,front,regions,out,run,warnings,quality='standard'):
    limit, tolerance, aperture, center, size = EYE_MODES[quality]
    def render(model,folder,*extra):
        run('review_kk_slider_expressions.py',model,folder,'--preview-only',*extra,blend=True,stage=folder.name)
        return review_frontal_iris(front,regions,fit,folder,output=folder,limits=(aperture,center,size))

    def gaps(review):
        return [eye['upper_contact']['bright_pixels'] for eye in review['eyes'].values()]

    def projection_error(review):
        total=0.
        for eye in review['eyes'].values():
            projection=eye['projection']
            if projection['status']=='measured':
                total+=np.linalg.norm(projection['center_error_xy_px'])+np.linalg.norm(projection['radius_error_xy_px'])
        return float(total)

    def stable(before,after,folder):
        for side,eye in before['eyes'].items():
            updated=after['eyes'][side]
            if eye['projection']['status']=='measured' and updated['projection']['status']!='measured':
                return False
            if eye['upper_contact']['bright_pixels']<updated['upper_contact']['bright_pixels']:
                return False
            if 'center_error_xy_px' in eye['pupil']:
                shift=updated['pupil'].get('center_error_xy_px')
                if shift is None or np.linalg.norm(shift)>np.linalg.norm(eye['pupil']['center_error_xy_px'])+.5:
                    return False
        poses=read(folder/'checks.json')['sample_poses']
        return all(not eye['overlaps'] for pose in poses.values() for eye in pose['iris'].values())

    preview=out/'eye_initial'
    review=render(candidate,preview)
    feedback={'initial_bright_pixels':gaps(review),'passes':[], 'quality':quality,
              'max_passes':limit,'bright_pixels_per_eye':tolerance}
    def needs_seam():
        return max(gaps(review), default=0)>tolerance

    for index in range(1,limit+1):
        seam=needs_seam()
        projections=[eye['projection'] for eye in review['eyes'].values()]
        adjust=any(p['status']=='measured' and (any(p['shift_px']) or p['scale']!=[1.,1.]) for p in projections)
        if not seam and not adjust:
            break
        instruction=preview/'iris_appearance_review.json'
        folder=out/f'eye_review_{index}'
        step={'stage':'lash_root' if seam else 'iris_uv','review':folder.name}
        if seam:
            root=out/f'lash_root_{index}'
            run('build_kk_lash_root_coverage.py','--source',candidate,'--fit',fit,'--out',root,
                '--feedback',instruction,blend=True,stage=root.name)
            model=root/'head_lash_root.blend'
            if (root/'rejected.json').is_file():
                rejection=read(root/'rejected.json')
                if (model.exists() or rejection['reason']!='root_alpha' or
                        not 0<=rejection['minimum']<rejection['required']==.85):
                    raise ValueError('睫毛修复候选状态异常')
                feedback['passes'].append(dict(stage='lash_root',accepted=False,
                                               candidate=root.name,rejection=rejection))
                warnings.append(f"第 {index} 轮睫毛根部不透明度 {rejection['minimum']:.3f} 低于 0.85，保留上一版。")
                break
            updated=render(model,folder)
            improved=sum(gaps(updated))<sum(gaps(review))
        else:
            updated=render(candidate,folder,'--iris-feedback',instruction)
            model=folder/'iris_corrected.blend'
            improved=projection_error(updated)<projection_error(review)
        accepted=improved and stable(review,updated,folder)
        step.update(accepted=accepted,bright_pixels=gaps(updated),projection_error=projection_error(updated))
        feedback['passes'].append(step)
        if not accepted:
            break
        candidate,preview,review=model,folder,updated
    feedback.update(final_bright_pixels=gaps(review),selected=preview.name)
    if needs_seam():
        warnings.append('上睫毛与虹膜交界处仍有亮缝，请查看正视对照。')
    if any(not eye['upper_contact']['checked_columns'] for eye in review['eyes'].values()):
        warnings.append('部分眼睛无法确认虹膜与上睑接触范围，请核对正视图。')
    final=out/'final_pose_review'
    shutil.copytree(preview,final,ignore=shutil.ignore_patterns('*.blend'))
    for name in ('iris_appearance_review.json','iris_appearance_review.png'):
        shutil.copy2(final/name,fit/name)
    return candidate,review,feedback


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('fit',type=Path)
    parser.add_argument('--iris',type=Path,required=True)
    parser.add_argument('--iris-pair',action='store_true')
    parser.add_argument('--quality',choices=EYE_MODES,default='standard')
    args=parser.parse_args()
    fit=args.fit.resolve()
    report=read(fit/'fit_report.json')
    if report['fit_method']!='native-sliders':
        raise ValueError('当前产物不是 KK 原生调参头模')
    front,regions=map(Path,report['inputs'])
    out=fit/'native_finish'
    out.mkdir()
    blender = str(configured('BLENDER_EXE'))

    def run(script, *values, env=None, blend=False, stage=None):
        prefix=[blender,'-b','-t','8','--python-exit-code','1','-P'] if blend else [sys.executable,'-X','utf8']
        cmd=[*prefix,str(ROOT/'tools'/script)]
        if blend and values:
            cmd.append('--')
        log=out/((stage or Path(script).stem)+'.log')
        with log.open('w',encoding='utf8') as stream:
            result=subprocess.run([*cmd,*map(str,values)],cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f'原生调参后处理失败，日志见 {log}')

    irisenv,_,warnings=prepare_character_iris(front,regions,args.iris,fit,args.iris_pair)
    iris=out/'iris'
    run('build_mikoto_iris_v02.py',blend=True,env=dict(os.environ,**irisenv,
        STB_KK_FIT_DIR=str(fit),STB_KK_STAGE_OUT=str(iris)))
    model=fit/'iris_appearance.blend'
    shutil.copy2(iris/'head_character_iris.blend',model)
    texture=out/'texture'
    for stage,extra in [('prepare',['--source',model]),('features',[]),('skin',['--skin-mode','rebuild_ears']),('export',[])]:
        run('kk_texture_flow.py',stage,'--out',texture,*extra,stage=stage,
            env=dict(os.environ,STB_KK_RENDER_LASH_FEEDBACK='1'))
    controls=out/'controls'
    run('review_kk_slider_expressions.py',texture/'delivery/head_textured.blend',controls,blend=True)
    iris_depth=out/'iris_depth'
    run('fit_kk_slider_iris_depth.py',controls/'head_native_slider_textured.blend',iris_depth,blend=True)
    iris_report=read(iris_depth/'report.json')
    lash=out/'lash'
    candidate=iris_depth/'head_iris_clearance.blend'
    run('fit_kk_slider_upper_lash_depth.py',candidate,lash,blend=True)
    lash_report=read(lash/'report.json')
    corrected=lash/'head_lash_clearance.blend'
    if corrected.is_file():
        candidate=corrected
    else:
        warnings.append('上睫毛需要独立贴合，保留本轮原生深度，并记录遮挡。')
    candidate,mouth=finish_mouth(candidate,fit,out,texture,run)
    brows=out/'maker_brows'
    brows.mkdir()
    brow_report={'sliders':prepare_brows(fit,brows)}
    run('kk_workbench_feature_bake.py',brows,'--maker-brows',candidate,'--fit',fit,
        blend=True,stage='maker_brows')
    candidate=brows/'head_features.blend'
    brow_report.update(read(brows/'maker_keys.json'))
    brow_report['bake']=read(brows/'bake_check.json')
    if brow_report['retained_input_sides']:
        warnings.append('Maker 眉毛贴图采样不足，沿用输入材质的侧别：'+'、'.join(brow_report['retained_input_sides'])+'。')
    if mouth['width']['status'] not in ('applied','native width retained'):
        warnings.append('本轮保留原生嘴宽，局部嘴宽调整需要单独核对。')
    cheek=out/'cheek_transition'
    run('build_kk_slider_cheek_transition.py',candidate,fit,cheek,blend=True)
    candidate=cheek/'head_cheek_uv_transition.blend'
    cheek_report=read(cheek/'checks.json')
    if len(cheek_report['sampled_cheek_sides'])<2:
        warnings.append('部分侧脸肤色有效样本不足，该侧过渡使用基础肤色。')
    preview=out/'final_pose_review'
    candidate,iris_appearance,feedback=review_eye_fit(candidate,fit,front,regions,out,run,warnings,args.quality)
    run('kk_native_rim.py',fit/'head.blend',candidate,out/'rim.json',blend=True)
    model=fit/'native_textured.blend'
    shutil.copy2(candidate,model)
    poses=read(preview/'checks.json')
    if any(eye['pupil']['status']=='not_measurable' for eye in iris_appearance['eyes'].values()):
        warnings.append('部分瞳孔特征无法可靠自动测量，请在虹膜与眼裂对照中核对。')
    if any(eye['aperture']['status']!='within_review_threshold' for eye in iris_appearance['eyes'].values()):
        warnings.append('眼裂轮廓需独立核对，请查看参考与模型的眼裂叠图。')
    if any(eye['pupil']['status']=='difference' for eye in iris_appearance['eyes'].values()):
        warnings.append('瞳孔中心或长宽与参考存在差异，可见虹膜外框不会代替这项检查。')
    image=Image.new('RGB',(1400,310),'#f7f5f0')
    draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('msyh.ttc',19)
    for i,(name,label) in enumerate([('neutral','默认睁眼'),('half_blink','半闭'),('closed','闭眼'),
                                     ('half_mouth','半开口'),('open_mouth','全开口')]):
        with Image.open(preview/(name+'.png')) as source:
            crop=source.convert('RGBA').crop((25,0,545,520)).resize((280,280),Image.Resampling.LANCZOS)
        image.paste(crop,(280*i,29),crop)
        draw.text((280*i+10,4),label,font=font,fill='black')
    image.save(fit/'native_expression_comparison.jpg',quality=94)
    warnings.extend(read(texture/'workflow.json').get('warnings',[]))
    bake=read(texture/'feature_stage/features/bake_check.json')
    if 'lower' in bake['artwork']['artwork']:
        warnings=[line for line in warnings if line!='下眼线仍为KK模板，尚未按角色参考制作']
        retained=bake.get('retained_input_lower_lash_sides',[])
        if retained:
            warnings.append('下睫毛沿用输入材质的侧别：'+'、'.join(retained)+'。')
    if iris_report['visible_overlap_samples']:
        warnings.append('可见虹膜与眼白仍有采样交叠，详见各档闭合量。')
    if any(pose['occluded'] for pose in lash_report.get('after',{}).values()):
        warnings.append('上睫毛仍有残余遮挡，详见各档闭合量。')
    summary=dict(model=model.name,neck=read(out/'rim.json'),visual='pending',warnings=warnings,eye_feedback=feedback,
                 pose_checks=poses,iris_depth=iris_report,iris_appearance=iris_appearance,lash_depth=lash_report,mouth=mouth,brows=brow_report,
                 cheek_transition=cheek_report,
                 texture_checks=read(texture/'delivery/checks.json'))
    (fit/'native_finish_report.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')


if __name__=='__main__':
    main()
