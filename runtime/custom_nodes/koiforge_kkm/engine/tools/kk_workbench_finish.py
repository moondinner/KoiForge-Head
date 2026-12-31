"""Run reusable, isolated KK finishing stages from a workbench fit result."""
from kkm_paths import configured
import argparse,json,os,subprocess,sys,shutil,hashlib
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from kk_neutral_template import kk,components
from kk_front_guides import register
from kk_iris_measure import measure_iris,check_width,sclera_labels
from kk_iris_pair import place_eye, read_pair
from kk_iris_visible_texture import preserve_visible
ROOT=Path(__file__).resolve().parents[1]
def registered_iris_placement(front,iris):
    """Reuse calibration only when both reference and texture match an asset chain."""
    hashes={hashlib.sha256(p.read_bytes()).hexdigest() for p in [front,iris]}
    for path in (ROOT/'Workflow/角色工作流').glob('*/workflow.json'):
        manifest=json.loads(path.read_text(encoding='utf8'));assets=manifest.get('assets',{})
        def ancestors(key,seen=None):
            seen=set() if seen is None else seen
            if key in seen:return set()
            seen.add(key);a=assets.get(key,{})
            return {a.get('sha256')} | set().union(*(ancestors(k,seen) for k in a.get('parents',[])))
        for key,a in assets.items():
            if a.get('role')!='technical_report' or not hashes.issubset(ancestors(key)):continue
            file=(ROOT/a['path']).resolve()
            if not file.is_relative_to(ROOT) or not file.is_file():continue
            if hashlib.sha256(file.read_bytes()).hexdigest()!=a.get('sha256'):continue
            report=json.loads(file.read_text(encoding='utf8'));settings=report.get('settings',{})
            if not all(n in settings for n in ['cf_Ohitomi_R02','cf_Ohitomi_L02']):continue
            return {n:{'center':s['source_center'],'radii':s['source_radii']} for n,s in settings.items()},str(file)
    return None,None
def prepare_character_iris(front,regions,iris,target,iris_pair=False):
    warnings=[]
    with np.load(ROOT/'cache/kk_neutral_template_v01/masks.npz') as d: masks=dict(d)
    labels,photo,reg=register(front,regions,masks)
    inverse=np.linalg.inv(np.vstack([reg['source_to_camera'],[0,0,1]]));placements={};iris_checks={}
    eyes=sorted(components(labels['eyes'],2,'eyes'),key=lambda mask:np.nonzero(mask)[1].mean())
    sclera=sclera_labels(regions,reg,photo.shape[:2])
    artwork_by_eye={}
    pair=None
    if iris_pair:
        with Image.open(front) as source:
            pair=read_pair(iris,source.size)
        calibrated,calibration_source=None,None
    else:
        calibrated,calibration_source=registered_iris_placement(front,iris)
    for name,mask in zip(['cf_Ohitomi_R02','cf_Ohitomi_L02'],eyes):
        if pair is not None:
            artwork_by_eye[name]=target/(name+'_complete_iris.png')
            try:
                placements[name],iris_checks[name]=place_eye(photo,mask,pair[len(placements)],reg,artwork_by_eye[name],sclera=sclera)
            except ValueError as error:
                side='画面左眼' if name=='cf_Ohitomi_R02' else '画面右眼'
                raise ValueError(f'{side}原图虹膜可见弧拟合失败：{error}') from error
            continue
        try: measured=measure_iris(photo,mask,sclera=sclera)
        except ValueError as measurement_error:
            if not calibrated:raise
            iris_checks[name]={'status':'archived calibration retained; automatic measurement rejected','reason':str(measurement_error)}
            warnings.append(name+': 遮挡或色区测量未通过，保留已登记校准，需独立复核')
            continue
        sourcecenter=(inverse@np.r_[measured['center_camera'],1])[:2]
        placements[name]={'center':sourcecenter.tolist(),'radii':(np.array(measured['radii_camera'])/reg['source_scale']).tolist()}
        measured['auto_width_ratio']=check_width(measured,placements[name]['radii'][0],reg['source_scale'])
        if calibrated:
            measured['archived_width_ratio']=2*calibrated[name]['radii'][0]*reg['source_scale']/measured['full_width_px']
            measured['status']='archived calibration retained, not silently replaced'
            if not .93<=measured['archived_width_ratio']<=1.07:warnings.append(name+': 已登记虹膜校准与本次遮挡校正完整宽度偏差超过7%，保留旧校准并标记待复核')
        iris_checks[name]=measured
    if calibrated:placements=calibrated
    elif iris_pair:warnings.append('双眼虹膜的中心和横纵尺寸来自原图可见弧拟合，遮挡区几何为椭圆外推，补全图仅提供遮挡区颜色')
    else:warnings.append('Full iris ellipse inferred from unoccluded rim; lid clipping excluded; pupil/vertical alignment needs visual review')
    overlay=np.asarray(photo).copy()
    for name,p in placements.items():
        center=(np.asarray(reg['source_to_camera'])@np.r_[p['center'],1])
        radii=np.asarray(p['radii'])*reg['source_scale']
        cv2.ellipse(overlay,tuple(np.rint(center).astype(int)),tuple(np.rint(radii).astype(int)),0,0,360,(0,180,70),2)
    Image.fromarray(overlay).save(target/'iris_calibration_overlay.png')
    eye_review={'measurements':iris_checks,'texture_identity':'AI or supplied texture; pupil, highlight and colour not automatically verified','lower_lash':'native template; not character-matched','visual':'pending','reference_sha256':hashlib.sha256(front.read_bytes()).hexdigest()}
    (target/'eye_reference_checks.json').write_text(json.dumps(eye_review,ensure_ascii=False,indent=2),encoding='utf8')
    warnings.extend(['虹膜内部颜色、瞳孔与高光尚需对照原图审查；尺寸通过不等于外观还原','下眼线仍为KK模板，尚未按角色参考制作'])
    placement=target/'iris_placement.json';placement.write_text(json.dumps(placements,indent=2),encoding='utf8')
    (target/'iris_placement_source.json').write_text(json.dumps({
        'registered_report':calibration_source,'automatic':not bool(calibrated),
        'input':'complete_iris_pair' if iris_pair else 'single_iris_texture',
        **({'geometry_source':'source_visible_arc'} if iris_pair else {}),
        'iris_sha256':hashlib.sha256(iris.read_bytes()).hexdigest(),
    },ensure_ascii=False),encoding='utf8')
    patched=target/'iris_visible_reference'
    visible_check=preserve_visible(photo,labels['eyes'],placements,reg,iris,patched,artwork_by_eye)
    eye_review['visible_texture']=visible_check
    eye_review['texture_identity']='original visible iris retained; AI only supplies unseen region; visual review pending'
    (target/'eye_reference_checks.json').write_text(json.dumps(eye_review,ensure_ascii=False,indent=2),encoding='utf8')
    return dict(STB_KK_IRIS=str(iris.resolve()),STB_KK_IRIS_PLACEMENT=str(placement),STB_KK_IRIS_VISIBLE_DIR=str(patched)), eye_review, warnings

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--fit',type=Path,required=True);ap.add_argument('--front',type=Path,required=True);ap.add_argument('--regions',type=Path,required=True);ap.add_argument('--iris',type=Path);ap.add_argument('--iris-pair',action='store_true');ap.add_argument('--features-blink',action='store_true');ap.add_argument('--closed',type=Path);a=ap.parse_args()
    if a.features_blink and not a.closed:raise ValueError('缺少AI闭眼参考，禁止使用旧比例闭合目标')
    target=a.fit.resolve();blender = str(configured('BLENDER_EXE'))
    env=dict(os.environ,STB_KK_FIT_DIR=str(target),STB_KK_FRONT=str(a.front.resolve()),STB_KK_REGIONS=str(a.regions.resolve()))
    if a.closed:env['STB_KK_CLOSED_REFERENCE']=str(a.closed.resolve())
    def run(script,stage=None,extra=(),blend=False):
        local=dict(env)
        if stage:local['STB_KK_STAGE_OUT']=str(stage)
        cmd=([blender,'-b','-t','8','--python-exit-code','1','-P',str(ROOT/'tools'/script),'--'] if blend else [sys.executable,'-X','utf8',str(ROOT/'tools'/script)])+list(extra)
        result=subprocess.run(cmd,cwd=ROOT,env=local,capture_output=True,text=True,encoding='utf8',errors='replace')
        (target/(script+'.log')).write_text(result.stdout+'\n'+result.stderr,encoding='utf8')
        if result.returncode:raise RuntimeError(script+': '+result.stderr[-1500:]+result.stdout[-1500:])
    run('finalize_kk_neutral_open_shell.py',extra=[str(target)],blend=True)
    source=target;model='head_open_KK.blend';warnings=[]
    if a.iris:
        iris_env,eye_review,warnings=prepare_character_iris(a.front,a.regions,a.iris,target,a.iris_pair)
        env.update(iris_env)
        source=target/'iris';run('build_mikoto_iris_v02.py',source,blend=True);model='head_character_iris.blend'
    env.update(STB_KK_SOURCE_DIR=str(source),STB_KK_SOURCE_MODEL=model)
    soft=target/'soft';run('prepare_mikoto_soft_features_v03.py',soft);run('build_mikoto_soft_features_v03.py',soft,blend=True)
    env.update(STB_KK_SOURCE_DIR=str(soft),STB_KK_SOURCE_MODEL='head_soft_nose_lips.blend',STB_KK_SOFT_DIR=str(soft))
    ears=target/'ears';run('prepare_mikoto_ears_v05.py',ears);run('build_mikoto_ears_v05.py',ears,blend=True)
    shutil.copy2(ears/'head_ears_reference.blend',target/'final.blend')
    font=ImageFont.truetype('msyh.ttc',22);sheet=Image.new('RGB',(1440,1020),'#f5f3ee');draw=ImageDraw.Draw(sheet)
    for i,(file,title) in enumerate([(target/'registered_front.png','角色参考'),(ears/'front.png','完成候选 · 正面'),(ears/'oblique.png','完成候选 · 35度'),(target/'front.png','拟合原版'),(ears/'profile.png','65度'),(ears/'rear.png','开放后侧 / 耳根固定')]):
        x=i%3*480;y=i//3*510;draw.text((x+8,y+5),title,font=font,fill='#333');sheet.paste(Image.open(file).convert('RGB').resize((480,480)),(x,y+30))
    sheet.save(target/'final_comparison.jpg',quality=93)
    reports={name:json.loads(p.read_text()) for name,p in [('soft',soft/'fit.json'),('ear_fit',ears/'fit.json'),('reload',ears/'reload.json')]}
    if a.iris:reports['eye_reference_checks']=eye_review
    reports.update(mode='full' if a.iris else 'shape',model='final.blend',visual='pending',chin='disabled',warnings=warnings,source_sha256=hashlib.sha256(a.front.read_bytes()).hexdigest(),iris_sha256=hashlib.sha256(a.iris.read_bytes()).hexdigest() if a.iris else None)
    (target/'finish_report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf8')
    if a.features_blink:
        features=target/'features';blink=target/'blink'
        run('kk_workbench_feature_art.py',extra=['--front',str(a.front),'--regions',str(a.regions),'--out',str(features)])
        run('kk_workbench_feature_bake.py',extra=[str(target)],blend=True)
        env.update(STB_KK_BLINK_OUT=str(blink),STB_KK_BLINK_MODEL=str(features/'head_features.blend'),STB_KK_BLINK_POSITIONS=str(features/'neutral_positions.npz'))
        run('prepare_kk_upload_blink_v05.py')
        run('kk_workbench_blink_build.py',extra=[str(target)],blend=True)
        shutil.copy2(blink/'head_blink.blend',target/'final.blend')
        frames=[]
        for t in [0,25,50,75,100,75,50,25]:
            frameimage=Image.new('RGB',(960,480),'#eee')
            for col,angle in enumerate([0,35]):frameimage.paste(Image.open(blink/f'blink_{t}_{angle}.png').convert('RGB').resize((480,480)),(480*col,0))
            frames.append(frameimage)
        frames[0].save(target/'blink.gif',save_all=True,append_images=frames[1:],duration=280,loop=0)
        contact=Image.new('RGB',(1800,760),'#f5f3ee');draw=ImageDraw.Draw(contact)
        for col,t in enumerate([0,25,50,75,100]):
            for row,angle in enumerate([0,35]):contact.paste(Image.open(blink/f'blink_{t}_{angle}.png').convert('RGB').resize((360,360)),(col*360,30+row*365))
            draw.text((col*360+8,3),f'Blink {t}%',font=font,fill='#333')
        contact.save(target/'final_comparison.jpg',quality=93)
        reports.update(mode='expressions',features=json.loads((features/'bake_check.json').read_text()),blink=json.loads((blink/'checks.json').read_text()),warnings=warnings+['HD brow/lash baking; AI front closure reference with inferred depth; visual review required'])
        (target/'finish_report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf8')
    if a.iris:
        yy,xx=np.nonzero(labels['eyes']|labels['brows'])
        box=np.array([max(0,xx.min()-25),max(0,yy.min()-20),min(1254,xx.max()+26),min(1254,yy.max()+35)])
        sheet=Image.new('RGB',(1400,400),'#f5f3ee');draw=ImageDraw.Draw(sheet)
        actual=target/'blink/blink_0_0.png' if a.features_blink else ears/'front.png'
        for col,(file,title) in enumerate([(target/'registered_front.png','原图眼部'),(actual,'模型眼部 · 瞳孔/高光/下眼线需审查')]):
            im=Image.open(file).convert('RGB');crop=tuple(np.rint(box*np.array([im.width/1254,im.height/1254]*2)).astype(int));im=im.crop(crop);zoom=min(680/im.width,330/im.height);im=im.resize((round(im.width*zoom),round(im.height*zoom)),Image.Resampling.LANCZOS);sheet.paste(im,(col*700+10,50));draw.text((col*700+10,10),title,font=font,fill='#333')
        sheet.save(target/'eye_reference_comparison.jpg',quality=95)
    # Required finishing contract: derive mouth frame/skin domains/bindings
    # from the current assembled model, including on migrated saved canvases.
    mouth=target/'mouth'
    run('build_kk_mouth_module.py',extra=['--source',str(target/'final.blend'),
        '--fit',str(target),'--out',str(mouth)],blend=True)
    shutil.copy2(mouth/'head_mouth_adapted.blend',target/'final.blend')
    mouth_report=json.loads((mouth/'report.json').read_text(encoding='utf8'))
    reports['mouth']={'version':1,'model':'mouth/head_mouth_adapted.blend','report':'mouth/report.json',
        'mapping':'mouth/bindings.json','mode_count':len(mouth_report['mapping']['rows']),
        'geometry_samples':len(mouth_report['geometry_samples']),
        'driver_mapping_samples':mouth_report['driver_mapping_samples'],
        'external_default_max_error':mouth_report['external_default_max_error']}
    reports['warnings'].append('嘴部已统一适配并接入原生牙舌映射；口腔深度含推断，视觉与游戏运行待审')
    (target/'finish_report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf8')
    mouth_sheet=Image.new('RGB',(1440,1530),'#f5f3ee');draw=ImageDraw.Draw(mouth_sheet)
    for i,(name,title) in enumerate([('default','闭口'),('half_open','半开'),('open','全开'),('smile','笑嘴'),('A','A'),('I','I'),('U','U'),('E','E'),('O','O')]):
        x=i%3*480;y=i//3*510;draw.text((x+10,y+4),title,font=font,fill='#333')
        mouth_sheet.paste(Image.open(mouth/(name+'_0.png')).convert('RGB'),(x,y+30))
    mouth_sheet.save(target/'mouth_comparison.jpg',quality=93)
if __name__=='__main__':main()
