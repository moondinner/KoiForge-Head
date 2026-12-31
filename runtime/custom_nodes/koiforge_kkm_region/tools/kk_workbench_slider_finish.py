"""Run the pinned workbench, dispatch only its upper eyelash steps to K0.3."""
import importlib.util,os,subprocess,sys,json,shutil,hashlib
from pathlib import Path

def main():
    path=Path(os.environ['KF_STOCK_FINISH']).resolve()
    os.environ['KK_BLENDER_TOOLS']=str(path.parent)
    os.chdir(path.parent.parent)
    sys.path.insert(0,str(path.parent))
    spec=importlib.util.spec_from_file_location('_stock_finish',path)
    stock=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=stock
    spec.loader.exec_module(stock)
    class Launch:
        count=0
        def __getattr__(self,name):return getattr(subprocess,name)
        def run(self,cmd,*args,**kw):
            original=str(path.with_name('fit_kk_slider_upper_lash_depth.py'))
            if original in cmd:
                i=cmd.index(original)
                if i<1 or cmd[i-1]!='-P' or self.count:raise RuntimeError('Unexpected lash call')
                cmd=list(cmd)
                cmd[i]=str(Path(__file__).resolve().with_name('lash_region.py'))
                self.count+=1
            root=str(path.with_name('build_kk_lash_root_coverage.py'))
            if root in cmd:
                i=cmd.index(root)
                if i<1 or cmd[i-1]!='-P':raise RuntimeError('Unexpected root call')
                cmd=list(cmd)
                cmd[i]=str(Path(__file__).resolve().with_name('root_region.py'))
                result=subprocess.run(cmd,*args,**kw)
                folder=Path(cmd[cmd.index('--out')+1])
                baked=folder/'head_lash_root.blend'
                if result.returncode or not baked.is_file():return result
                # Newly opaque root texels were absent from the first solve.
                # Re-evaluate them before the stock visual feedback accepts a candidate.
                follow=folder/'contact'
                check=cmd[:i]+[str(Path(__file__).resolve().with_name('lash_region.py')),'--',str(baked),str(follow)]
                result=subprocess.run(check,*args,**kw)
                if result.returncode:return result
                def read(p):return json.loads(p.read_text('utf8'))
                first=read(folder.parent/'lash/report.json')
                extra=read(follow/'report.json')
                if extra.get('occluded_samples_after')!=0:raise RuntimeError('Unverified lash root clearance')
                for key,bound in first['depth_limits'].items():
                    if first['max_forward_offset'][key]+extra['max_forward_offset'][key]>bound:
                        raise ValueError('Cumulative upper lash depth budget exceeded')
                report=read(folder/'report.json')
                report['coverage_model_sha256']=report['model_sha256']
                report['coverage_geometry_unchanged']=report.pop('geometry_uv_all_shape_keys_unchanged')
                report['contact']=extra
                report['scope']='native UV root coverage followed by isolated Y clearance for newly opaque texels'
                baked.rename(folder/'coverage_before_contact.blend')
                shutil.copyfile(follow/'head_lash_clearance.blend',baked)
                report['model_sha256']=hashlib.sha256(baked.read_bytes()).hexdigest()
                (folder/'report.json').write_text(json.dumps(report,indent=2),'utf8')
                return result
            return subprocess.run(cmd,*args,**kw)
    launcher=Launch()
    stock.subprocess=launcher
    stock.main()
    if launcher.count!=1:raise RuntimeError('Lash fit did not run')
if __name__=='__main__':main()
