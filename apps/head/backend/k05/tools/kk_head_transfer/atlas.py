"""Flatten multiple reference-projection images into the legacy skin slot."""
import json
from pathlib import Path
from PIL import Image

def flatten(folder):
    folder=Path(folder);file=folder/'projection.json'
    data=json.loads(file.read_text(encoding='utf8'))
    (folder/'projection_source.json').write_text(json.dumps(data),encoding='utf8')
    report={}
    for name,skin in data.items():
        materials=skin.pop('projection_materials')
        images=list(dict.fromkeys(m['image'] for m in materials.values()))
        if len(images)==1:
            for t in skin['tris']:t.pop('source_slot',None)
            report[name]={'images':1,'uv_unchanged':True};continue
        source={key:Image.open(folder/key).convert('RGBA') for key in images}
        pad=8;width=sum(im.width+2*pad for im in source.values());height=max(im.height+2*pad for im in source.values())
        atlas=Image.new('RGBA',(width,height));rects={};x=0
        for key,im in source.items():
            w,h=im.size;rects[key]=(x+pad,pad,w,h)
            atlas.paste(im,(x+pad,pad))
            atlas.paste(im.crop((0,0,1,h)).resize((pad,h)),(x,pad))
            atlas.paste(im.crop((w-1,0,w,h)).resize((pad,h)),(x+pad+w,pad))
            atlas.paste(atlas.crop((x,pad,x+w+2*pad,pad+1)).resize((w+2*pad,pad)),(x,0))
            atlas.paste(atlas.crop((x,pad+h-1,x+w+2*pad,pad+h)).resize((w+2*pad,height-pad-h)),(x,pad+h))
            assert atlas.crop((x+pad,pad,x+pad+w,pad+h)).tobytes()==im.tobytes()
            x+=w+2*pad
        error=0
        for tri in skin['tris']:
            slot=str(tri.pop('source_slot'))
            if tri['slot']==1:continue
            x,y,w,h=rects[materials[slot]['image']]
            for uv in tri['uv']:
                u,v=uv
                if not (0<=u<=1 and 0<=v<=1):raise ValueError(f'{name}: projection UV outside image; requires border-safe bake')
                uv[:]=[(x+u*w)/width,1-(y+(1-v)*h)/height]
                error=max(error,abs((uv[0]*width-x)/w-u),abs(1-((1-uv[1])*height-y)/h-v))
        filename=name+'_skin_atlas.png';atlas.save(folder/filename)
        with Image.open(folder/filename) as saved:assert saved.tobytes()==atlas.tobytes()
        skin['image']=filename
        report[name]={'images':len(images),'source_pixels_exact':True,'uv_inverse_max_error':error,'size':[width,height],'padding':pad,'rects':rects}
    file.write_text(json.dumps(data),encoding='utf8')
    (folder/'projection_atlas_checks.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    return report
