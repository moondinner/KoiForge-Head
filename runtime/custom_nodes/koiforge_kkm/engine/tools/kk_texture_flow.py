"""Independent, checkpointed reference-material workflow. Never writes game assets."""
from kkm_paths import configured
import argparse, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
ROOT=Path(__file__).resolve().parents[1]
def read(p): return json.loads(Path(p).read_text(encoding='utf8'))
def write(p,d): Path(p).write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def execute(out,script,args=(),blend=False,env=None):
    blender = str(configured('BLENDER_EXE'))
    cmd=([blender,'-b','-t','8','--python-exit-code','1','-P',str(ROOT/'tools'/script),'--'] if blend else [sys.executable,'-X','utf8',str(ROOT/'tools'/script)])+list(map(str,args))
    logfile=out/(script+'.log')
    with logfile.open('w',encoding='utf8') as log:
        result=subprocess.run(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    if result.returncode:
        lines=logfile.read_text(encoding='utf8',errors='replace').splitlines()
        errors=[line for line in lines if line.startswith(('ValueError:','AssertionError:','RuntimeError:'))]
        raise RuntimeError((errors[-1] if errors else script+' failed')+'；日志：'+str(logfile))
def run(stage,out,source=None,features='rebuild',appearance='warm',skin_mode='rebuild'):
    out=Path(out).resolve()
    if stage=='prepare':
        baseline=None
        visual_preset=source=='visual:sailor-v09'
        if visual_preset:
            manifest=read(ROOT/'Workflow/角色工作流/水手服琥珀眼/workflow.json');asset=manifest['assets']['ear08_model'];source=str(ROOT/asset['path'])
            if sha(source)!=asset['sha256']:raise ValueError('v09来源模型指纹已改变')
        if source=='baseline:sailor-20261205-2202':
            folder=ROOT/'output/baseline_sailor_20261205_2202';baseline=read(folder/'baseline.json')
            for key in ['final','front','regions']:
                asset=baseline['assets'][key]
                if sha(folder/asset['path'])!=asset['sha256']:raise ValueError('固定基准指纹改变：'+key)
            source=str(folder/baseline['assets']['final']['path'])
        if source.startswith('trial-'): source=str(ROOT/'output/workbench_kk_neutral'/source/'result')
        p=Path(source).resolve()
        if not p.is_relative_to(ROOT): raise ValueError('模型须位于本工程中')
        fit=p if p.is_dir() else p.parent
        if baseline:
            fit=fit.parent;locked=read(folder/'snapshot_hashes.json')
            for name in ['fit_report.json','guides.svg','registered_front.png']:
                q=fit/name
                if sha(q)!=locked.get(q.relative_to(folder).as_posix()):raise ValueError('固定基准依赖指纹改变：'+name)
        model=(fit/'geometry_before_texture.blend' if (fit/'geometry_before_texture.blend').exists() else fit/'final.blend') if p.is_dir() else p
        if p.is_dir() and not model.is_file() and (fit/'head.blend').is_file():model=fit/'head.blend'
        if not model.is_file() or not (fit/'fit_report.json').is_file(): raise ValueError('请选择建模运行目录或带配套拟合记录的Blend；会自动读取配准，无需手填JSON')
        report=read(fit/'fit_report.json');input_records=report.get('texture_inputs',report['inputs']);files=list(input_records)
        front=Path(files[0]);regions=Path(files[1])
        if baseline:
            front=folder/baseline['assets']['front']['path'];regions=folder/baseline['assets']['regions']['path']
            input_records={str(front):baseline['assets']['front']['sha256'],str(regions):baseline['assets']['regions']['sha256']}
        for path in [front,regions]:
            if not path.is_file() or sha(path)!=input_records[str(path)]:raise ValueError('上游参考指纹不一致：'+str(path))
        out.mkdir(parents=True,exist_ok=True)
        shutil.copy2(model,out/'source.blend');shutil.copy2(model,out/'current.blend')
        for name in ['fit_report.json','guides.svg','registered_front.png']:
            if name=='registered_front.png' and not (fit/name).exists():
                import cv2,numpy as np
                im=np.asarray(Image.open(front).convert('RGB'));im=cv2.warpAffine(im,np.asarray(report['registration']['source_to_camera']),(1254,1254),flags=cv2.INTER_CUBIC,borderValue=(255,255,255));Image.fromarray(im).save(out/name)
            else:shutil.copy2(fit/name,out/name)
        inp=out/'input';inp.mkdir()
        for src,name in [(front,'front.png'),(regions,'regions.png')]:Image.open(src).convert('RGB').save(inp/name)
        baseline_preview=fit/'gray_final_comparison.jpg'
        if not baseline_preview.exists():baseline_preview=fit/'final_comparison.jpg'
        if baseline_preview.exists():shutil.copy2(baseline_preview,out/'geometry_comparison.jpg')
        d={'source':str(model),'source_sha256':sha(model),'fit_source':str(fit),'front_sha256':sha(front),'regions_sha256':sha(regions),'stages':['prepare'],'visual':'pending','warnings':['侧面、耳部采用参考投影与肤色过渡，尚未独立重绘UV；需视觉审查。','虹膜默认保留输入模型已确认材质，不自动重新生成。']}
        if baseline:d['baseline']={'id':baseline['id'],'scope':'frozen geometry and source materials; separate replay, never promotes current role base','geometry_rebuilt':False}
        if visual_preset:d['visual_preset']='sailor-v09; uses registered v08 source, preserves iris/brows/lashes'
        prior=fit/'workflow.json'
        if not prior.exists():prior=fit/'finish_report.json'
        if prior.exists():
            d['warnings']=list(dict.fromkeys(d['warnings']+read(prior).get('warnings',[])))
        d['calibration_records']=[]
        for name in ['iris_placement.json','iris_placement_source.json','eye_reference_checks.json']:
            q=fit/name
            if q.exists():
                (out/'calibration').mkdir(exist_ok=True);shutil.copy2(q,out/'calibration'/name);d['calibration_records'].append({'path':'calibration/'+name,'source':str(q),'sha256':sha(q)})
        if (fit/'calibration').is_dir():
            shutil.copytree(fit/'calibration',out/'calibration',dirs_exist_ok=True)
            for q in (out/'calibration').iterdir():
                if q.is_file() and not any(x['path']=='calibration/'+q.name for x in d['calibration_records']):d['calibration_records'].append({'path':'calibration/'+q.name,'source':str(fit/'calibration'/q.name),'sha256':sha(q)})
        placement_source=out/'calibration/iris_placement_source.json'
        if placement_source.exists():
            registered=read(placement_source).get('registered_report')
            if registered:
                q=Path(registered).resolve()
                if q.is_relative_to(ROOT) and q.is_file():
                    shutil.copy2(q,out/'calibration/registered_calibration.json')
                    d['calibration_records'].append({'path':'calibration/registered_calibration.json','source':str(q),'sha256':sha(q)})
        d['calibration_status']='upstream records retained; no remeasurement' if d['calibration_records'] else 'source calibration unavailable; existing iris retained without claiming recalibration'
        for binding in [fit/'mouth_bindings.json',fit/'mouth/bindings.json']:
            if binding.is_file():
                shutil.copy2(binding,out/'mouth_bindings.json')
                d['mouth_binding']={'path':'mouth_bindings.json','source':str(binding),'sha256':sha(binding)}
                break
        d['prepared_regions_sha256']=sha(inp/'regions.png')
        write(out/'workflow.json',d)
    else:
        d=read(out/'workflow.json')
        dependencies={'features':'prepare','skin':'features','export':'skin'}
        if dependencies[stage] not in d['stages']:raise ValueError('缺少上游阶段：'+dependencies[stage])
        if stage in d['stages']:raise ValueError('该阶段已完成；请新建运行以保留可追溯结果')
        env=dict(os.environ,STB_KK_FIT_DIR=str(out),STB_KK_SKIN_REFERENCE_DIR=str(out/'input'),STB_KK_SKIN_OUT=str(out/'skin'),STB_KK_SKIN_SOURCE=str(out/'current.blend'),STB_KK_APPEARANCE=appearance)
        if (out/'ai/checks.json').exists():
            request=read(out/'ai/request.json')
            if sha(out/'input/front.png')!=request['front_sha256'] or sha(out/'input/regions.png')!=request['regions_sha256']:raise ValueError('AI观察后参考或分区已改变，请重新观察')
            for name,digest in read(out/'ai/checks.json').get('mask_sha256',{}).items():
                if Path(name).name!=name or sha(out/'ai'/name)!=digest:raise ValueError('AI轮廓指纹不一致')
            env['STB_KK_AI_ART']=str(out/'ai')
        if stage=='features':
            d['feature_mode']=features
            d['effective_regions_sha256']=sha(out/'input/regions.png')
            d['supplemented_regions']=d['effective_regions_sha256']!=d.get('prepared_regions_sha256',d['regions_sha256'])
            if features=='rebuild':
                stage_dir=out/'feature_stage';stage_dir.mkdir();shutil.copy2(out/'current.blend',stage_dir/'final.blend');shutil.copy2(out/'fit_report.json',stage_dir/'fit_report.json')
                feature_args=['--front',out/'input/front.png','--regions',out/'input/regions.png',
                              '--out',stage_dir/'features','--include-lower','--source-colour']
                if read(out/'fit_report.json').get('fit_method')=='native-sliders':
                    feature_args.append('--allow-missing-lower')
                execute(out,'kk_workbench_feature_art_aligned.py',feature_args,env=env)
                art=read(stage_dir/'features/art.json');d['art']=art
                if art['lower_semantic_pixels']<100:d['warnings'].append('下睫毛分区较少，不能认定完整还原；请在分区补充入口检查细节。')
                execute(out,'kk_workbench_feature_bake.py',[stage_dir],True,env)
                baked=stage_dir/'features/head_features.blend'
                if env.get('STB_KK_RENDER_LASH_FEEDBACK')=='1':
                    # Native lash depth must be solved before measuring the rendered seam.
                    d['lash_root_stage']='native_render_feedback'
                    shutil.copy2(baked,out/'current.blend')
                else:
                    try:
                        execute(out,'build_kk_lash_root_coverage.py',['--source',baked,'--fit',out,'--out',out/'lash_root'],True,env)
                    except RuntimeError as error:
                        if read(out/'fit_report.json').get('fit_method')!='native-sliders' or 'Lash root mismatch exceeds 4 camera pixels' not in str(error):
                            raise
                        d['warnings'].append('上睫毛根部与参考偏差超过 4 像素，沿用已烘焙眉睫，根部轮廓需另行贴合。')
                        shutil.copy2(baked,out/'current.blend')
                    else:
                        shutil.copy2(out/'lash_root/head_lash_root.blend',out/'current.blend')
        elif stage=='skin':
            (out/'skin').mkdir()
            if skin_mode=='preserve_ears':
                execute(out,'build_kk_preserved_skin.py',blend=True,env=env)
            else:
                execute(out,'prepare_kk_texture_skin.py',env=env)
                if skin_mode=='rebuild_ears':execute(out,'prepare_kk_texture_domains.py',env=env)
                execute(out,'build_kk_texture_skin.py',blend=True,env=env)
                if skin_mode=='rebuild_ears':
                    shutil.copy2(out/'skin/head_textured.blend',out/'current.blend')
                    execute(out,'build_kk_preserved_skin.py',blend=True,env=env)
            d['skin_mode']=skin_mode
            shutil.copy2(out/'skin/head_textured.blend',out/'current.blend')
            d['appearance']=read(out/'skin/appearance.json')
            font=ImageFont.truetype('msyh.ttc',22);sheet=Image.new('RGB',(1920,520),'white');draw=ImageDraw.Draw(sheet)
            for i,(file,label) in enumerate([(out/'registered_front.png','角色参考'),(out/'skin/front.png','贴图正面'),(out/'skin/oblique.png','35度'),(out/'skin/profile.png','65度 · 接缝待审')]):
                im=Image.open(file).convert('RGBA').resize((480,480));bg=Image.new('RGBA',im.size,'white');bg.alpha_composite(im);sheet.paste(bg.convert('RGB'),(480*i,40));draw.text((480*i+8,8),label,font=font,fill='#333')
            sheet.save(out/'comparison.jpg',quality=94)
        elif stage=='export':
            execute(out,'export_kk_texture_flow.py',[out],True,env)
            d['delivery']=str(out/'delivery');d['checks']=read(out/'delivery/checks.json')
        d['stages'].append(stage);write(out/'workflow.json',d)
        if stage=='export':shutil.copy2(out/'workflow.json',out/'delivery/workflow.json')
    return d
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['prepare','features','skin','export']);p.add_argument('--out',required=True);p.add_argument('--source');p.add_argument('--features',choices=['rebuild','preserve'],default='rebuild');p.add_argument('--appearance',choices=['warm','preserve'],default='warm');p.add_argument('--skin-mode',choices=['rebuild','preserve_ears','rebuild_ears'],default='rebuild');a=p.parse_args();run(a.stage,a.out,a.source,a.features,a.appearance,a.skin_mode)
