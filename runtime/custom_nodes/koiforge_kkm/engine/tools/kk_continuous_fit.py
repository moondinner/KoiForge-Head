"""Continuous native KK fitting, with independent ears and coupled oral depth transport."""
import numpy as np,cv2
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter1d
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
import fit_kk_neutral as legacy
kk=legacy.kk

def full_face_mask(cache=None):
 cache=cache or legacy.ROOT/"cache/kk_neutral_template_v01"
 records,_=kk.meshes();r=records['cf_O_face'];f=r['faces'];e=np.vstack([f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]]);n=len(r['pos'])
 a=coo_matrix((np.ones(2*len(e)),(np.r_[e[:,0],e[:,1]],np.r_[e[:,1],e[:,0]])),shape=(n,n)).tocsr();_,labels=connected_components(a);main=labels==np.argmax(np.bincount(labels))
 xy=np.rint(kk.project(r['pos'])).astype('int32');mask=np.zeros((kk.N,kk.N),np.uint8)
 for tri in f[np.all(main[f],axis=1)]:cv2.fillConvexPoly(mask,xy[tri],1)
 cap=kk.read(cache/'crown.json');cv2.fillConvexPoly(mask,cv2.convexHull(np.rint(kk.project(np.array(cap['vertices']))).astype('int32')),1)
 return mask.astype(bool)

def make_field(pairs,seam,source,target,cache=None,*,mouth_depth_compensation=True):
 cache=cache or legacy.ROOT/"cache/kk_neutral_template_v01"
 full=full_face_mask(cache);semantic=kk.read(cache/"landmarks.json")
 # Align semantic vertical levels monotonically, including the complete lateral face.
 sy=np.array([legacy.visible_span(source['skin'],1)[0],legacy.center(source['eyes'])[1],semantic['nose'][1],semantic['mouth'][1][1],legacy.visible_span(source['skin'],1)[1]])
 ty=np.array([legacy.visible_span(target['skin'],1)[0],legacy.center(target['eyes'])[1],legacy.center(target['nose'])[1],legacy.mouth_points(target['mouth'])[1,1],legacy.visible_span(target['skin'],1)[1]])
 vertical=PchipInterpolator(sy,ty,extrapolate=True)
 def bands(mask):
  ys=np.where(mask.any(1))[0];s=np.array([legacy.section(mask,y) for y in ys]);return ys,gaussian_filter1d(s.mean(1),18),gaussian_filter1d(np.maximum(np.ptp(s,axis=1)/2,1),18)
 src=bands(full);dst=bands(target['skin'])
 def global_map(uv):
  x,y=uv.T;z=vertical(np.clip(y,sy[0],sy[-1]));z+=np.where(y<sy[0],y-sy[0],np.where(y>sy[-1],y-sy[-1],0))
  c=np.interp(y,src[0],src[1]);r=np.interp(y,src[0],src[2]);tc=np.interp(z,dst[0],dst[1]);tr=np.interp(z,dst[0],dst[2])
  return np.column_stack((tc+(x-c)*tr/r,z))
 selected=[(a,b) for tag,a,b in pairs if tag in ('eyes','nose','mouth')];a,b=np.moveaxis(np.asarray(selected),1,0);a=global_map(a)
 from scipy.interpolate import RBFInterpolator
 boundary_y=np.linspace(ty[0]+20,ty[-1]-20,32)
 boundary_c=np.interp(boundary_y,dst[0],dst[1]);boundary_r=np.interp(boundary_y,dst[0],dst[2])
 boundary=np.vstack([np.column_stack((boundary_c+sign*boundary_r,boundary_y)) for sign in [-1,1]])
 field=RBFInterpolator(np.vstack((a,boundary)),np.vstack((b-a,np.zeros_like(boundary))),kernel="thin_plate_spline",smoothing=80)
 # Check local projected orientation and back off feature displacement if needed.
 y,x=np.where(target['skin']);sample=np.column_stack((x[::12],y[::12])).astype(float)
 def detail(uv,strength):return uv+strength*field(uv)
 strength=1.
 while strength>.05:
  dx=detail(sample+[.25,0],strength)-detail(sample-[.25,0],strength);dy=detail(sample+[0,.25],strength)-detail(sample-[0,.25],strength)
  determinant=(dx[:,0]*dy[:,1]-dx[:,1]*dy[:,0])/.25
  if determinant.min()>.15:break
  strength*=.8
 if strength<.8:raise ValueError('五官拟合无法在保持局部方向的同时达到目标强度，停止输出')
 protected=cKDTree(seam)
 # Keep the established chin construction. Only the strip below the mouth
 # blends into it; the lower chin uses the old field exactly, including depth.
 chin_field=legacy.legacy_fit_field(pairs,seam,source,target)
 chin_gap=sy[-1]-sy[3]
 chin_start=sy[3]+.18*chin_gap
 chin_full=sy[3]+.50*chin_gap
 def chin_weight(points):
  return legacy.smoothstep((kk.project(points)[:,1]-chin_start)/(chin_full-chin_start))
 from scipy.ndimage import distance_transform_edt,map_coordinates,gaussian_filter
 native_records,_=kk.meshes();native=native_records['cf_O_face']['pos'];uv=kk.project(native)
 mouth_pairs=np.array([(a,b) for tag,a,b in pairs if tag=='mouth']);mouth_scale=float(np.clip(np.ptp(mouth_pairs[:,1,0])/np.ptp(mouth_pairs[:,0,0]),.35,1));mouth_center=mouth_pairs[:,0].mean(0)
 x,z=((uv-mouth_center)/[180,150]).T;r=np.hypot(x,z)
 def basis(x,z):return np.column_stack((np.ones(len(x)),x,z,x*x,x*z,z*z))
 sample=(r>1)&(r<1.8)&(native[:,1]<-.035)&(uv[:,1]>sy[1]+50)
 if sample.sum()<20:raise ValueError('Insufficient native mouth support')
 coeff=np.linalg.lstsq(basis(x[sample],z[sample]),native[sample,1],rcond=None)[0]
 _,depth=kk.raster(native_records,['cf_O_face']);nearest=distance_transform_edt(~np.isfinite(depth),return_distances=False,return_indices=True);depth=gaussian_filter(depth[tuple(nearest)],3)
 def mouth_depth(points):
  uv=kk.project(points);x,z=((uv-mouth_center)/[180,150]).T;r=np.hypot(x,z)
  relief=np.minimum(map_coordinates(depth,uv.T[::-1],order=1,mode='nearest')-basis(x,z)@coeff,0)
  weight=np.maximum(0,1-r*r)**2*(1-legacy.smoothstep((points[:,1]+.015)/.025))
  return (mouth_scale-1)*relief*weight
 def move(points):
  uv=kk.project(points);mapped=detail(global_map(uv),strength);shift=mapped-uv
  # Neck seam is the only local exception; no front/back attenuation of facial deformation.
  shift*=legacy.smoothstep((protected.query(points)[0]-.001)/.012)[:,None]
  out=points.astype(float).copy();out[:,0]+=shift[:,0]/kk.SCALE;out[:,2]-=shift[:,1]/kk.SCALE
  if mouth_depth_compensation:
   out[:,1]+=mouth_depth(points)*legacy.smoothstep((protected.query(points)[0]-.001)/.012)
  weight=chin_weight(points)
  old_chin=chin_field(points)
  out+=weight[:,None]*(old_chin-out)
  out[weight==1]=old_chin[weight==1]
  return out
 def adapt_ears(native,fitted):
  if not target['ears'].any():
   move.diagnostics['ear_fit']={'method':'no ear reference; continuous native fit retained','downstream_refit':False}
   return fitted
  from scipy.sparse import diags
  from scipy.sparse.linalg import spsolve
  f=native_records['cf_O_face']['faces'];e=np.vstack((f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]));A=coo_matrix((np.ones(len(e)*2),(np.r_[e[:,0],e[:,1]],np.r_[e[:,1],e[:,0]])),shape=(len(native),len(native))).tocsr();_,lab=connected_components(A);main=np.flatnonzero(lab==np.argmax(np.bincount(lab)))
  ears=sorted([np.flatnonzero(lab==i) for i in np.unique(lab) if (lab==i).sum()==221],key=lambda ids:native[ids,0].mean());result=fitted.copy();reports=[]
  for ids,mask in zip(ears,legacy.components(target['ears'],2,'ears')):
   tri=f[np.all(np.isin(f,ids),axis=1)];edge=np.sort(np.vstack((tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]])),axis=1);unique,counts=np.unique(edge,axis=0,return_counts=True);rim=np.unique(unique[counts==1]);dist,near=cKDTree(native[main]).query(native[rim]);assert dist.max()<1e-7
   a=native[ids];xy=kk.project(a);yy,xx=np.where(mask);dstlo=np.array([xx.min(),yy.min()]);dstspan=np.array([np.ptp(xx),np.ptp(yy)]);uv=dstlo+(xy-xy.min(0))*dstspan/np.ptp(xy,axis=0)
   desired=a.copy();desired[:,0]+=(uv[:,0]-xy[:,0])/kk.SCALE;desired[:,2]-=(uv[:,1]-xy[:,1])/kk.SCALE
   desired[:,1]+=np.mean(fitted[rim,1]-native[rim,1]);local={int(v):j for j,v in enumerate(ids)};root=np.array([local[int(v)] for v in rim]);free=np.setdiff1d(np.arange(len(ids)),root)
   adjacency=A[ids][:,ids].copy();adjacency.data[:]=1;degree=np.asarray(adjacency.sum(1)).ravel();L=diags(degree)-adjacency
   distance=cKDTree(native[rim]).query(a)[0];W=diags(.4*legacy.smoothstep(distance/.018));M=(L+W).tocsc();correction=np.zeros_like(a);correction[root]=fitted[main[near]]-desired[root];correction[free]=spsolve(M[free][:,free],-M[free][:,root]@correction[root]);candidate=desired+correction
   # A single step factor preserves smoothness; per-vertex clipping creates folds.
   localtri=np.array([[local[int(v)] for v in t] for t in tri]);base=fitted[ids];t=base[localtri];normal=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);step=1.
   while step>.1:
    test=base+(candidate-base)*step;t=test[localtri];now=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0])
    if np.all(np.sum(now*normal,axis=1)>0):break
    step*=.8
   if step<=.1:raise ValueError('Ear fitting cannot preserve native surface orientation')
   result[ids]=test;result[rim]=fitted[main[near]]
   reports.append({'side':int(np.sign(a[:,0].mean())),'global_step':step,'root_gap':float(np.linalg.norm(result[rim]-result[main[near]],axis=1).max()),'vertices':len(ids)})
  move.diagnostics['ear_fit']={'method':'native affine contour fit with harmonic root correction','ears':reports,'downstream_refit':False}
  return result
 move.adapt_ears=adapt_ears
 move.allowed_depth=tuple(native_records)
 move.chin_weight=chin_weight
 move.diagnostics={'version':1,'method':'full-topology silhouette, monotone height map, continuous depth-independent feature field','feature_strength':strength,'sampled_min_projected_jacobian':float(determinant.min()),'ear_field':'independent native ear fit; shared face field is not applied twice','native_full_face_mask_pixels':int(full.sum()),'mouth_depth':{'width_ratio':mouth_scale,'maximum_change':float(mouth_depth(native).max()),'method':'shared front-surface transport of skin and oral parts','inferred':True}}
 move.diagnostics['chin']={'method':'legacy_fit_field','new_depth_disabled_in_chin':True,
                           'native_transition_rows':[float(chin_start),float(chin_full)],
                           'user_request':'下巴的制作不用改，就用原来的方法'}
 if not mouth_depth_compensation:
  move.diagnostics['mouth_depth'].update(maximum_change=0.,method='disabled')
 return move


def outer_face_metrics(record,target):
 """Evaluate the actual main-face silhouette, including temples, not only chin."""
 p=record['pos'];f=record['faces'];e=np.vstack((f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]))
 _,labels=connected_components(coo_matrix((np.ones(len(e)),(e[:,0],e[:,1])),shape=(len(p),len(p))),directed=False)
 main=labels==np.argmax(np.bincount(labels));mask=np.zeros((kk.N,kk.N),np.uint8)
 uv=np.rint(kk.project(p)).astype('int32')
 for t in f[np.all(main[f],axis=1)]:cv2.fillConvexPoly(mask,uv[t],1)
 low=int(legacy.center(target['eyes'])[1]-150);high=int(legacy.visible_span(target['skin'],1)[1]-4)
 cheek_end=int(legacy.center(target['mouth'])[1]+20);all_errors=[];cheek_errors=[]
 for y in range(low,high):
  if mask[y].any() and target['skin'][y].any():
   error=abs(legacy.section(mask,y)-legacy.section(target['skin'],y));all_errors.extend(error)
   if y<cheek_end:cheek_errors.extend(error)
 def stats(values):return {'mean_px':float(np.mean(values)),'p95_px':float(np.percentile(values,95)),'max_px':float(np.max(values))}
 return {'full_lateral':stats(all_errors),'temple_to_mouth':stats(cheek_errors),
         'rows':[low,high],'cheek_end':cheek_end,'protected_neck_included_in_full_lateral':True}
