"""Private subprocess. The installed KKM entry point remains untouched."""
import os,sys,json,argparse
from pathlib import Path

def main():
    flags=argparse.ArgumentParser(add_help=False)
    flags.add_argument('--strength',type=float,required=True)
    flags.add_argument('--guard',type=float,required=True)
    opt,rest=flags.parse_known_args()
    sys.argv[1:]=rest
    sys.path[:0]=[str(Path(__file__).resolve().parents[1]),os.environ['KF_CORE_TOOLS']]
    import fit_kk_neutral as fit
    import kk_native_slider_fit as ns
    import control
    native=ns.fit_native_sliders
    def adjusted(path,*args):
        crown,linear,report,info=control.solve(native,path,*args,strength=opt.strength,guard=opt.guard)
        info.update(schema='kkm-width-v1',strength=opt.strength,guard=opt.guard,
                    bands=['eyes','cheek','mouth','jaw'],unit='percent vs registered labels',
                    edit_columns=['row','original_x','corrected_x'])
        (Path(path).parent/'width_report.json').write_text(
            json.dumps(info,ensure_ascii=False,allow_nan=False,indent=2),'utf8')
        return crown,linear,report
    ns.fit_native_sliders=adjusted
    try:
        fit.main()
    finally:
        ns.fit_native_sliders=native

if __name__=='__main__':main()
