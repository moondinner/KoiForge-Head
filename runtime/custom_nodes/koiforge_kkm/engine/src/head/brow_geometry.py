"""SVG contours and smooth depth fields. No Blender context or ambient arguments."""
import re
import xml.etree.ElementTree as ET
import numpy as np


def terms(x,z):return np.column_stack([np.ones_like(x),x,z,x*x,x*z,z*z,x**3,x*x*z,x*z*z,z**3])


def outline(d, spacing):
    pts=[]
    for op,raw in re.findall(r'([MCZ])([^MCZ]*)',d):
        if op=='Z':continue
        v=np.array(raw.split(),float).reshape(-1,2)
        if op=='M':cur=v[0];continue
        t=np.linspace(0,1,25,endpoint=False)[:,None];u=1-t
        pts.extend(u**3*cur+3*u*u*t*v[0]+3*u*t*t*v[1]+t**3*v[2]);cur=v[-1]
    a=np.array(pts);b=np.roll(a,-1,axis=0);q=[]
    for p,r in zip(a,b):
        if not q or np.linalg.norm(p-q[-1])>spacing:q.append(p)
    return np.array(q)


def feature_contours(svg):
    for element in ET.parse(svg).getroot().iter():
        name=element.get('id','')
        if name.startswith('lash_'):
            name='upper_'+name.removeprefix('lash_')
        if not name.startswith(('brow_','upper_','lower_')):
            continue
        d=element.get('d','')
        loops=re.findall(r'M[^M]+',d)
        for index,loop in enumerate(loops,1):
            if not loop.rstrip().endswith('Z'):
                raise ValueError('眼部轮廓未闭合：'+name)
            part=name
            if name.endswith(('_left','_right')):
                kind,side=name.rsplit('_',1)
                side='R' if side=='left' else 'L'
                part=f'lower_{side}_{index:02d}' if kind=='lower' else f'{kind}_{index:02d}_{side}'
            elif len(loops)>1:
                stem,side=name.rsplit('_',1)
                part=f'{stem}_{index:02d}_{side}'
            yield part,loop


def depth(xx,zz,*,name,mx,mz,cf,corner,tip_trail,rootcf=None,lift_span=None):
    xx,zz=np.asarray(xx),np.asarray(zz);y=terms((xx-mx)/.2,(zz-mz)/.2)@cf
    if name.startswith('upper_'):
        outward=(corner-xx) if name.endswith('_R') else (xx-corner)
        t=np.clip((outward+.008)/.035,0,1);w=t*t*(3-2*t)
        lim=terms(np.full_like(xx,(corner-mx)/.2),(zz-mz)/.2)@cf+tip_trail
        excess=np.maximum(0,y-lim);y-=w*(excess-.008*np.tanh(excess/.008))
    if name.startswith('lower_'):
        t=np.clip((np.polyval(rootcf,(xx-mx)/.2)-zz)/lift_span,0,1)
        y-=.0012*t*t*(3-2*t)
    return y
