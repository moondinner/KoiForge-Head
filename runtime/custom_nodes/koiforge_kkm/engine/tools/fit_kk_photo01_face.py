"""Prepare Photo 01's fixed-topology neutral fit in the KK export coordinate frame."""
from kkm_paths import configured
import json
import os
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from PIL import Image
from scipy.interpolate import RBFInterpolator
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / 'references/kk_head_fit/photo_01_front_v01'
OUT = Path(os.environ.get('STB_PHOTO01_OUTPUT', ROOT / 'output/kk_photo01_face_v01'))
KK = ROOT / 'resources/kk_blendshapes_v36'
N = 1254
SCALE = 3650
ORIGIN = np.array([630., 685.])
Z0 = 1.435
COLORS = {'skin': '#ff80a0', 'ears': '#ffff00', 'eyes': '#00ffff', 'brows': '#00ff00',
          'lashes': '#000000', 'nose': '#0000ff', 'mouth': '#ff0000'}


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def project(points):
    return ORIGIN + (points[:, [0, 2]] - [0, Z0]) * [SCALE, -SCALE]


def guides():
    rgb = np.asarray(Image.open(REF / 'flat_regions.png').convert('RGB'), dtype=np.float32)
    colors = list(COLORS.values()) + ['#ffffff']
    palette = np.array([list(bytes.fromhex(c[1:])) for c in colors])
    labels = np.argmin(np.linalg.norm(rgb[:, :, None] - palette, axis=3), axis=2)
    root = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', viewBox=f'0 0 {N} {N}')
    photo = np.array(Image.open(REF / 'bald_front.png').convert('RGB'))
    paths = {}
    for idx, (name, color) in enumerate(COLORS.items()):
        mask = (labels == idx).astype('uint8')
        if name == 'skin':
            mask = ((labels != len(COLORS)) & (labels != 1)).astype('uint8')
        curves = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        curves = sorted((c for c in curves if cv2.contourArea(c) > 22), key=lambda c: c[:, 0, 0].mean())
        paths[name] = []
        for c in curves:
            poly = cv2.approxPolyDP(c, .9, True)[:, 0]
            paths[name].append(poly)
            path = 'M ' + ' L '.join(f'{x} {y}' for x,y in poly) + ' Z'
            ET.SubElement(root, 'path', id=f'{name}_{len(paths[name])}', d=path, fill=color)
            cv2.polylines(photo, [poly], True, (25, 145, 115), 2, cv2.LINE_AA)
    ET.ElementTree(root).write(OUT / 'guides.svg', encoding='utf-8')
    Image.fromarray(photo).save(OUT / 'guides_overlay.jpg', quality=94)
    return paths


def meshes():
    geometry = read(ROOT / 'resources/kk_head_alignment_v34/reference_geometry.json')
    manifest = read(KK / 'source_manifest.json')
    src = np.load(KK / 'source_channels.npz')
    records = {}
    for r in manifest['renderers']:
        if 'namida' in r['name'] or 'canine' in r['name']:
            continue
        k = r['prefix']
        records[r['name']] = dict(pos=src[k+'_neutral'], faces=src[k+'_faces'], uv=src[k+'_uv'],
                                  ids=r['source_global_vertices'], record=r)
    for group in geometry['groups']:
        if group['name'].startswith('cf_m_hitomi_00_'):
            records[group['name'].split('00_')[1]] = dict(pos=np.array(group['vertices']),
                faces=np.array(group['faces']), uv=np.array(group['uv']), ids=group['source_vertex_indices'])
    return records, np.asarray(geometry['seam'])


def raster(records, names, texture=None):
    """Orthographic depth and visible component IDs, with optional texture alpha cutoff."""
    zbuf = np.full((N,N), np.inf)
    ids = np.zeros((N,N), np.uint8)
    for label, name in enumerate(names, 1):
        item = records[name]
        p = item['pos']
        pixels = project(p)
        im = None if not texture else texture.get(name)
        for face in item['faces']:
            tri = pixels[face]
            xmin,ymin = np.maximum(0, np.floor(tri.min(0)).astype(int))
            xmax,ymax = np.minimum(N-1, np.ceil(tri.max(0)).astype(int))
            if xmin>xmax or ymin>ymax:
                continue
            x = np.arange(xmin,xmax+1)[None,:] - tri[0,0]
            y = np.arange(ymin,ymax+1)[:,None] - tri[0,1]
            (ax,ay),(bx,by) = tri[1:] - tri[0]
            det = ax*by-ay*bx
            if abs(det)<1e-7:
                continue
            u, v = (by*x-bx*y)/det, (ax*y-ay*x)/det
            w = 1-u-v
            depth = w*p[face[0],1] + u*p[face[1],1] + v*p[face[2],1]
            region = np.s_[ymin:ymax+1,xmin:xmax+1]
            visible = (w>=0)&(u>=0)&(v>=0)&(depth<zbuf[region])
            if im is not None:
                uv = item['uv'][face]
                st = w[:,:,None]*uv[0]+u[:,:,None]*uv[1]+v[:,:,None]*uv[2]
                tx = np.clip(np.rint(st[:,:,0]*(im.shape[1]-1)).astype(int),0,im.shape[1]-1)
                ty = np.clip(np.rint((1-st[:,:,1])*(im.shape[0]-1)).astype(int),0,im.shape[0]-1)
                visible &= im[ty,tx,3]>95
            zbuf[region][visible] = depth[visible]
            ids[region][visible] = label
    return ids,zbuf


def reference_masks(paths):
    result = {}
    for name, curves in paths.items():
        mask = np.zeros((N,N),np.uint8)
        cv2.fillPoly(mask, curves, 1)
        result[name] = mask.astype(bool)
    return result


def native_features(records):
    texture_dir = configured('KK_PMX_EXPORT')
    brow = 'cf_O_mayuge'
    alpha = np.asarray(Image.open(texture_dir / 'cf_m_mayuge_00_MT_CT.png').convert('RGBA'))
    names = ['cf_O_face','cf_Ohitomi_R','cf_Ohitomi_L',brow]
    ids, depth = raster(records,names,{brow:alpha})
    skin = (ids>0) & (depth<-.026)
    eyes = (ids==2)|(ids==3)
    return {'skin':skin, 'eyes':eyes, 'brows':ids==4, 'surface':ids>0}, depth


def anchors(native, target, depth):
    pairs = []
    def add(name, a, b):
        pairs.append((name, np.asarray(a,float).tolist(), np.asarray(b,float).tolist()))
    def ends(mask, row):
        xs = np.flatnonzero(mask[row])
        return xs[[0,-1]]
    for y,ty in [(325,325),(390,390),(480,480),(575,586),(627,645),(680,708),
                 (747,785),(809,856),(860,905),(910,960),(949,999),(980,1030)]:
        area = native['surface'] if y<630 else native['skin']
        for x,tx in zip(ends(area,y),ends(target['skin'],ty)):
            add('outline',(x,y),(tx,ty))
    for kind in ['eyes','brows']:
        for half in [np.arange(N)<N//2,np.arange(N)>=N//2]:
            def features(mask):
                yy,xx=np.nonzero(mask & half)
                coords=[]
                for ratio in [.02,.18,.37,.55,.75,.94,.985]:
                    x=round(xx.min()+(xx.max()-xx.min())*ratio)
                    ys=yy[xx==x]
                    if not len(ys):
                        ys=yy[np.abs(xx-x)<=1]
                    if kind=='brows':
                        coords.append((x,np.mean(ys)))
                    else:
                        coords.extend([(x,ys.min()),(x,ys.max())])
                return coords
            for a,b in zip(features(native[kind]),features(target[kind])):
                add(kind,a,b)
    cx=int(ORIGIN[0])
    nose_y=765+np.argmin(depth[765:830,cx])
    mouth_y=868+np.argmax(depth[868:882,cx])
    for name,sy in [('nose',nose_y),('mouth',mouth_y)]:
        yy,xx=np.nonzero(target[name])
        add(name,(cx,sy),(xx.mean(),yy.mean()))
        if name=='mouth':
            for sign,tx in [(-1,xx.min()),(1,xx.max())]:
                add(name,(cx+sign*52,sy-4),(tx,yy.mean()-1))
    for mask,name in [(native['surface'],'ears')]:
        for sign in [-1,1]:
            for y,ty in [(660,693),(720,753),(775,814)]:
                i=0 if sign<0 else 1
                add(name,(ends(mask,y)[i],y),(ends(target['ears'],ty)[i],ty))
    chins=[]
    for mask in [native['skin'],target['skin']]:
        yy,xx=np.nonzero(mask)
        chins.append((np.mean(xx[yy==yy.max()]),yy.max()))
    add('chin',*chins)
    return pairs


def skull_preview(item):
    # Follow the upper native boundary to construct a detachable crown study.
    from collections import Counter, defaultdict
    coords, original, inverse = np.unique(item['original'].round(6),axis=0,return_index=True,return_inverse=True)
    faces=inverse[item['faces']]
    edges=Counter(tuple(sorted((a,b))) for face in faces for a,b in zip(face,np.roll(face,-1)))
    adj=defaultdict(list)
    for (a,b),count in edges.items():
        if count==1:
            adj[a].append(b)
            adj[b].append(a)
    start=max(adj,key=lambda i:coords[i,2])
    loop=[start]
    prev=-1
    while True:
        nxt=next(i for i in adj[loop[-1]] if i!=prev)
        if nxt==start:
            break
        prev=loop[-1]
        loop.append(nxt)
    assert len(loop)==54
    rim=item['pos'][original[loop]]
    center=np.array([0.,-.004,1.463])
    radii=np.array([.099,.101,Z0+(ORIGIN[1]-141)/SCALE-center[2]])
    vectors=(rim-center)/radii
    lengths=np.linalg.norm(vectors,axis=1)
    unit=vectors/lengths[:,None]
    pole=np.array([0.,.74,.673])
    pole/=np.linalg.norm(pole)
    angle=np.arccos(np.clip(unit@pole,-1,1))
    rings=[rim]
    count=28
    for t in np.arange(1,count)/count:
        directions=(np.sin((1-t)*angle)[:,None]*unit+np.sin(t*angle)[:,None]*pole)/np.sin(angle)[:,None]
        rings.append(center+radii*directions*(1+(lengths[:,None]-1)*(1-t)**3))
    v=np.vstack([*rings,center+radii*pole])
    n=len(loop)
    fs=[[j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i]
        for j in range(count-1) for i in range(n)]
    fs.extend([[(count-1)*n+i,(count-1)*n+(i+1)%n,len(v)-1] for i in range(n)])
    return v,fs


def fit():
    paths=guides()
    target=reference_masks(paths)
    records,seam=meshes()
    native,depth=native_features(records)
    pairs=anchors(native,target,depth)
    a=np.asarray([i[1] for i in pairs])
    b=np.asarray([i[2] for i in pairs])
    warp=RBFInterpolator(a/100,(b-a),smoothing=.012,kernel='thin_plate_spline')
    face=records['cf_O_face']
    seam_tree=cKDTree(seam)
    arrays={}
    for name,r in records.items():
        p=r['pos'].astype(float)
        d=seam_tree.query(p)[0]
        scale=np.clip((d-.007)/.030,0,1)
        scale=scale*scale*(3-2*scale)
        shift=warp(project(p)/100)*scale[:,None]
        v=p.copy()
        v[:,0]+=shift[:,0]/SCALE
        v[:,2]-=shift[:,1]/SCALE
        r['original']=p
        r['pos']=v
        arrays[name]=v
    # A 2D calibration fit; hold native anteroposterior depth throughout.
    cap,capfaces=skull_preview(face)
    cap_info={'faces':capfaces,'vertices':cap.tolist()}
    (OUT/'crown.json').write_text(json.dumps(cap_info),encoding='utf8')
    actual,_=native_features(records)
    overlay=np.array(Image.open(REF/'bald_front.png').convert('RGB'))
    metrics={}
    for name in ['skin','eyes','brows']:
        def boundary(mask):
            return mask & ~cv2.erode(mask.astype('uint8'),np.ones((3,3),np.uint8)).astype(bool)
        wanted=boundary(target[name])
        dist=cv2.distanceTransform((~wanted).astype('uint8'),cv2.DIST_L2,5)
        for stage,mask in [('native',native[name]),('fit',actual[name])]:
            edges=boundary(mask)
            if name=='skin':
                edges[:850]=False
            pts=dist[edges]
            metrics[name+'_'+stage]=dict(mean_px=float(pts.mean()),p95_px=float(np.percentile(pts,95)))
            if stage=='fit':
                overlay[cv2.dilate(edges.astype('uint8'),np.ones((3,3),np.uint8)).astype(bool)]=(0,128,129)
    # Visible nose tip and three closed-lip landmarks in the verified KK point order.
    for name,indices in [('nose',[1458]),('mouth',[1184,1197,1269])]:
        points=project(face['pos'][indices])
        for point in np.rint(points).astype(int):
            cv2.circle(overlay,tuple(point),3,(0,128,129),-1,cv2.LINE_AA)
        metrics[name+'_mesh_landmarks_px']=points.tolist()
    Image.fromarray(overlay).save(OUT/'fit_overlay.jpg',quality=94)
    np.savez_compressed(OUT/'neutral_positions.npz',**arrays)
    import inspect_kk_native_v34 as native_kk
    pmx=native_kk.read_pmx()
    groups={}
    for name,r in records.items():
        groups[name]=[]
        for idx in r['ids']:
            d=pmx.vertices[idx].deform
            assert type(d).__name__=='Bdef4'
            weights={}
            for j in range(4):
                weight=getattr(d,'weight'+str(j))
                if weight>0:
                    bone=pmx.bones[getattr(d,'index'+str(j))].name
                    weights[bone]=weights.get(bone,0)+weight
            groups[name].append(weights)
    (OUT/'weights.json').write_text(json.dumps(groups,ensure_ascii=False),encoding='utf8')
    dist,indices=cKDTree(face['original']).query(seam)
    assert max(dist)<2e-6 and np.max(np.abs(face['original'][indices]-face['pos'][indices]))<1e-9
    report=dict(anchors=pairs,projection=dict(origin=ORIGIN.tolist(),z0=Z0,pixels_per_unit=SCALE),
        metrics=metrics,locked_body_matches=len(indices),scalp_rim_vertices=54,
        status='neutral fit candidate; crown and profile inferred; user review pending')
    (OUT/'fit_report.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(metrics)


if __name__=='__main__':
    if (OUT/'kk_photo01_neutral.blend').exists():
        raise SystemExit('Use STB_PHOTO01_OUTPUT to select a new version directory.')
    OUT.mkdir(parents=True,exist_ok=True)
    fit()
