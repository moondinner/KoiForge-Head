"""Complete native-head geometry export, independently read back from zipmod.

Native game materials/UV and skeleton are explicitly preserved. This contract
does not claim to export Blender shaders or to prove in-game behaviour.
"""
import copy, hashlib, json, struct, subprocess, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
import numpy as np
import UnityPy

REQUIRED={'cf_O_face','cf_O_noseline','cf_O_mayuge','cf_O_eyeline','cf_O_eyeline_low',
          'cf_Ohitomi_L','cf_Ohitomi_R','cf_Ohitomi_L02','cf_Ohitomi_R02','cf_O_tooth','o_tang'}
STOCK_ONLY={'cf_O_namida_S':'optional tear effect','cf_O_namida_M':'optional tear effect',
            'cf_O_namida_L':'optional tear effect','cf_O_canine':'optional fang effect',
            'cf_O_gag_eye_00':'special cartoon eye','cf_O_gag_eye_01':'special cartoon eye',
            'cf_O_gag_eye_02':'special cartoon eye','cf_O_face_atari':'collision-only head'}

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,value):p.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')

def validate_contract(contract):
    if contract.get('schema')!=2 or set(contract.get('required_components',[]))!=REQUIRED or set(contract.get('parts',{}))!=REQUIRED:
        raise ValueError('Incomplete head assembly contract')
    for name,part in contract['parts'].items():
        n=part['vertex_count']
        for values in [part['basis'],*part['shapes'].values()]:
            a=np.asarray(values)
            if a.shape!=(n,3) or not np.isfinite(a).all():raise ValueError('Invalid geometry: '+name)
        for category in ('eye_','kuti_'):
            if name=='cf_O_face' and not any(k.startswith(category) for k in part['shapes']):
                raise ValueError('Missing complete face channel family: '+category)


def meshes(env):return {o.read_typetree()['m_Name']:(o,o.read_typetree()) for o in env.objects if o.type.name=='Mesh'}

def triangles(mesh):
    if mesh.get('m_IndexFormat',0)!=0:raise ValueError('Unsupported native index format')
    return np.array(list(struct.iter_unpack('<HHH',bytes(mesh['m_IndexBuffer']))),dtype=int)

def vector_view(mesh,buffer,channel=0):
    data=mesh['m_VertexData'];channels=data['m_Channels'];c=channels[channel]
    if c['stream']!=0 or c['format']!=0 or c['dimension']!=3:
        raise ValueError('Unsupported vertex stream layout')
    active=[c for c in channels if c['stream']==0 and c['dimension']]
    if any(c['format']!=0 for c in active):raise ValueError('Unsupported vertex format')
    stride=max(c['offset']+4*c['dimension'] for c in active)
    return np.ndarray((data['m_VertexCount'],3),dtype='<f4',buffer=buffer,
                      offset=c['offset'],strides=(stride,4))

def positions(mesh):return vector_view(mesh,bytes(mesh['m_VertexData']['m_DataSize'])).astype(float)

def shape_arrays(mesh):
    result={};shapes=mesh['m_Shapes'];count=mesh['m_VertexData']['m_VertexCount']
    for channel in shapes['channels']:
        if channel['frameCount']!=1:raise ValueError('Unsupported multi-frame channel')
        frame=shapes['shapes'][channel['frameIndex']];delta=np.zeros((count,3))
        for v in shapes['vertices'][frame['firstVertex']:frame['firstVertex']+frame['vertexCount']]:
            delta[v['index']]=[v['vertex'][a] for a in 'xyz']
        if channel['name'] in result:raise ValueError('Duplicate native channel')
        result[channel['name']]=delta
    return result

def normals(p,tri):
    v=p[tri];cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);result=np.zeros_like(p)
    for i in range(3):np.add.at(result,tri[:,i],cross)
    length=np.linalg.norm(result,axis=1);result/=np.maximum(length[:,None],1e-20)
    return result

def controller_bindings(env):
    objects={o.path_id:o for o in env.objects}
    controls=[o.read_typetree() for o in env.objects if o.type.name=='MonoBehaviour' and 'EyesCtrl' in o.read_typetree()]
    if len(controls)!=1:raise ValueError('Native face controller missing/ambiguous')
    controller=controls[0];result={}
    for family in ('EyesCtrl','EyebrowCtrl','MouthCtrl'):
        targets=[]
        for entry in controller[family]['FBSTarget']:
            target=objects[entry['ObjTarget']['m_PathID']];tree=target.read_typetree()
            if target.type.name=='GameObject':
                candidates=[objects[v['component']['m_PathID']] for v in tree['m_Component']]
                candidates=[o for o in candidates if o.type.name=='SkinnedMeshRenderer']
                if len(candidates)!=1:raise ValueError('Ambiguous expression renderer')
                tree=candidates[0].read_typetree()
            mesh=objects[tree['m_Mesh']['m_PathID']].read_typetree();channels=mesh['m_Shapes']['channels']
            if mesh['m_Name'] not in REQUIRED|set(STOCK_ONLY):raise ValueError('Unregistered controller target')
            pairs=[]
            for pair in entry['PtnSet']:
                resolved={}
                for key in ('Close','Open'):
                    index=pair[key]
                    if index<0:resolved[key]=None
                    elif index>=len(channels):raise ValueError('Controller references missing shape index')
                    else:resolved[key]=channels[index]['name']
                pairs.append(resolved)
            targets.append(dict(mesh=mesh['m_Name'],pairs=pairs,policy='authored' if mesh['m_Name'] in REQUIRED else STOCK_ONLY[mesh['m_Name']]))
        if len({len(t['pairs']) for t in targets})!=1:raise ValueError('Unequal mode tables')
        result[family]=targets
    return result

def pose_weights(contract,mapping,family,mode,opening):
    result={name:part['defaults'].copy() for name,part in contract['parts'].items()}
    for target in mapping[family]:
        name=target['mesh']
        if name not in result:continue
        keys={v for p in target['pairs'] for v in p.values() if v is not None}
        for key in keys:result[name][key]=0.
        pair=target['pairs'][mode]
        for key,weight in [('Close',1-opening),('Open',opening)]:
            channel=pair[key]
            if channel:result[name][channel]+=weight
    return result

def evaluate(base,shapes,weights):
    result=base.copy()
    for name,value in weights.items():
        if value:result+=shapes[name]*value
    return result

def verify(env,contract,matrix,translation,expected_bindings):
    """Only reads deserialized bundle arrays; expected geometry comes from source."""
    validate_contract(contract);actual=meshes(env);mapping=controller_bindings(env)
    if mapping!=expected_bindings:raise ValueError('Package controller binding differs from source native controller')
    results={};decoded={};inverse=np.linalg.inv(matrix)
    for name,part in contract['parts'].items():
        if name not in actual:raise ValueError('Package mesh missing: '+name)
        _,mesh=actual[name];base=positions(mesh);shapes=shape_arrays(mesh)
        tri=triangles(mesh);signature=hashlib.sha256(json.dumps(sorted(tuple(sorted(map(int,t))) for t in tri),separators=(',',':')).encode()).hexdigest()
        if signature!=part['topology'] or set(shapes)!=set(part['shapes']):raise ValueError('Topology/channel completeness failed: '+name)
        wanted=np.asarray(part['basis'])@matrix+translation
        error=float(np.max(np.abs(base-wanted)))
        if error>3e-7:raise ValueError('Stale or incorrect base geometry: '+name)
        max_delta=0.
        for key,source in part['shapes'].items():
            e=float(np.max(np.abs(shapes[key]-np.asarray(source)@matrix)));max_delta=max(max_delta,e)
            if e>3e-7:raise ValueError('Incorrect/missing shape data: '+name+'/'+key)
        decoded[name]=(base,shapes)
        results[name]={'basis_max_error':error,'shape_max_error':max_delta,'shape_count':len(shapes),'vertices':len(base)}
    tests=[];replay={}
    for family,targets in mapping.items():
        for mode in range(len(targets[0]['pairs'])):
            for opening in (0.,.25,.5,.75,1.):
                weights=pose_weights(contract,mapping,family,mode,opening);maximum=0.
                for name,part in contract['parts'].items():
                    a=evaluate(*decoded[name],weights[name]);b=evaluate(np.asarray(part['basis']),{k:np.asarray(v) for k,v in part['shapes'].items()},weights[name])@matrix+translation
                    error=float(np.max(np.abs(a-b)));maximum=max(maximum,error)
                    if not np.isfinite(a).all() or error>6e-7:raise ValueError('Package pose mismatch: '+family+'/'+name)
                tests.append({'family':family,'mode':mode,'opening':opening,'max_error':maximum})
    # Replay actual serialized positions back into the authoring frame.
    for label,family,mode,opening in [('eye_open','EyesCtrl',0,1.),('eye_micro','EyesCtrl',0,.7),('eye_half','EyesCtrl',0,.5),('eye_closed','EyesCtrl',0,0.),('mouth_open','MouthCtrl',0,1.),('mouth_smile','MouthCtrl',1,1.)]:
        weights=pose_weights(contract,mapping,family,mode,opening)
        replay[label]={name:((evaluate(*decoded[name],weights[name])-translation)@inverse).tolist() for name in decoded}
    return {'components':results,'pose_checks':tests,'bindings':mapping,'material_policy':contract['material_policy'],
            'source_geometry':'passed','package_geometry':'passed','package_visual':'pending','game_runtime':'not_tested'},replay

def verify_interfaces(actual,stock,contract):
    original={o.path_id:o for o in stock.objects};renderers=set()
    named=meshes(actual);names={o.path_id:name for name,(o,t) in named.items()}
    for obj in actual.objects:
        if obj.path_id not in original:raise ValueError('Unexpected serialized object')
        if obj.type.name not in ('Mesh','SkinnedMeshRenderer','Transform','MonoBehaviour'):continue
        tree=obj.read_typetree();old=original[obj.path_id].read_typetree()
        if obj.type.name=='Mesh':
            name=tree['m_Name']
            if name not in REQUIRED:
                if tree!=old:raise ValueError('Stock-only effect unexpectedly changed: '+name)
                continue
            for key in ('m_BindPose','m_BoneNameHashes','m_RootBoneNameHash','m_IndexBuffer','m_SubMeshes'):
                if tree.get(key)!=old.get(key):raise ValueError('Native mesh interface changed: '+name+'/'+key)
            d=tree['m_VertexData'];od=old['m_VertexData']
            if d['m_Channels']!=od['m_Channels']:raise ValueError('Vertex layout changed')
            a=np.frombuffer(bytes(d['m_DataSize']),dtype='u1');b=np.frombuffer(bytes(od['m_DataSize']),dtype='u1')
            if len(a)!=len(b):raise ValueError('Vertex stream size changed')
            mask=np.ones(len(a),dtype=bool);stride=max(c['offset']+4*c['dimension'] for c in d['m_Channels'] if c['stream']==0 and c['dimension'])
            for i in range(d['m_VertexCount']):mask[i*stride:i*stride+24]=False
            if not np.array_equal(a[mask],b[mask]):raise ValueError('UV/tangent/skinning data changed: '+name)
        elif obj.type.name=='SkinnedMeshRenderer':
            for key in ('m_Mesh','m_Bones','m_RootBone','m_Materials','m_GameObject'):
                if tree.get(key)!=old.get(key):raise ValueError('Renderer binding changed: '+key)
            name=names.get(tree['m_Mesh']['m_PathID'])
            if name in REQUIRED:
                renderers.add(name);channels=named[name][1]['m_Shapes']['channels']
                expected=[contract['parts'][name]['defaults'][c['name']]*100 for c in channels]
                if not np.allclose(tree['m_BlendShapeWeights'],expected,atol=2e-5):raise ValueError('Default expression weights lost: '+name)
        elif tree!=old:raise ValueError('Native transform/controller changed')
    if renderers!=REQUIRED:raise ValueError('Incomplete authored renderer binding coverage')
    return {'all_authored_renderers_bound':True,'native_skeleton_uv_material_interfaces_preserved':True,'default_weights_verified':True,'stock_only_effects_unchanged':True}

def build(args,stage,registration):
    root=Path(__file__).resolve().parents[1];stock=args.game/'abdata/chara/bo_head_00.unity3d'
    input_paths=[args.blend,stock,args.calibration,args.calibration.with_name('source_manifest.json')]
    if args.mouth_bindings:input_paths.append(args.mouth_bindings.resolve())
    hashes={str(p):digest(p) for p in input_paths};contract_path=stage/'source_contract.json'
    transfer=getattr(args,'transfer_dir',None)
    if transfer:
        manifest=json.loads((transfer/'manifest.json').read_text(encoding='utf8'))
        geometry=transfer/'geometry.json'
        if digest(geometry)!=manifest['files_sha256']['geometry.json']:
            raise ValueError('Type 01 geometry fingerprint mismatch')
        raw=json.loads(geometry.read_text(encoding='utf8'))
        raw['source']=str(args.blend)
        contract_path.write_text(json.dumps(raw),encoding='utf8')
    else:
        subprocess.run([str(args.blender),'-b','--factory-startup','--disable-autoexec',str(args.blend),
                        '--python-exit-code','1','-P',str(root/'tools/export_kk_native_head_face.py'),'--',str(contract_path)],check=True)
    contract=json.loads(contract_path.read_text(encoding='utf8'));validate_contract(contract)
    if contract['source_sha256']!=hashes[str(args.blend)]:raise ValueError('Export source fingerprint mismatch')
    env=UnityPy.load(str(stock));table=meshes(env);original_bindings=controller_bindings(env)
    unknown=set(table)-REQUIRED-set(STOCK_ONLY)
    if unknown:raise ValueError('Unclassified native mesh: '+str(unknown))
    # A single assembly transform. Do not independently fit each part, and do
    # not subtract the already posed neutral and then add default keys again.
    manifest=json.loads(args.calibration.with_name('source_manifest.json').read_text(encoding='utf8'))
    prefix=next(r['prefix'] for r in manifest['renderers'] if r['name']=='cf_O_face')
    with np.load(args.calibration) as arrays:calibration=arrays[prefix+'_base'].astype(float)
    axes=np.array([[-1.,0,0],[0,0,-1.],[0,1.,0]])
    native=positions(table['cf_O_face'][1]);ref=calibration@axes;center=ref-ref.mean(0)
    scale=float(np.sum(center*(native-native.mean(0)))/np.sum(center**2));matrix=axes*scale
    translation=native.mean(0)-ref.mean(0)*scale
    residual=float(np.quantile(np.linalg.norm(calibration@matrix+translation-native,axis=1),.95))
    if not .8<scale<1.4 or residual>.015:raise ValueError('Unsupported common head placement calibration')
    # Cache only the stock-derived geometry. Always rebuild registration, materials and the final archive.
    hit=False
    if transfer:
        key=hashlib.sha256(json.dumps([contract['parts'],digest(stock),digest(args.calibration),
            digest(args.calibration.with_name('source_manifest.json')),digest(Path(__file__)),UnityPy.__version__,np.__version__],
            separators=(',',':')).encode()).hexdigest()
        cache=stage.parent/'geometry_cache'/key
        try:
            meta=json.loads((cache/'index.json').read_text(encoding='utf8'))
            data=(cache/'mesh.unity3d').read_bytes()
            if meta['key']==key and hashlib.sha256(data).hexdigest()==meta['sha256']:
                changed=meta['components']
                env=UnityPy.load(data)
                hit=True
        except (OSError,ValueError,KeyError):
            pass
    if not hit:
        bounds={};changed=[]
        for name,part in contract['parts'].items():
            if name not in table:raise ValueError('Missing stock renderer: '+name)
            obj,mesh=table[name];tri=triangles(mesh)
            signature=hashlib.sha256(json.dumps(sorted(tuple(sorted(map(int,t))) for t in tri),separators=(',',':')).encode()).hexdigest()
            keys=mesh['m_Shapes']['channels']
            if signature!=part['topology'] or {c['name'] for c in keys}!=set(part['shapes']):raise ValueError('Native/source mesh identity differs: '+name)
            base=np.asarray(part['basis'])@matrix+translation;normal=normals(base,tri)
            buffer=bytearray(mesh['m_VertexData']['m_DataSize']);vector_view(mesh,buffer)[:]=base;vector_view(mesh,buffer,1)[:]=normal
            mesh['m_VertexData']['m_DataSize']=bytes(buffer)
            shapes=mesh['m_Shapes'];frames={};low=base.min(0);high=base.max(0)
            for channel in keys:
                if channel['frameCount']!=1:raise ValueError('Unsupported multi-frame shape')
                delta=np.asarray(part['shapes'][channel['name']])@matrix;target=base+delta
                low=np.minimum(low,target.min(0));high=np.maximum(high,target.max(0))
                nd=normals(target,tri)-normal;selected=np.flatnonzero(np.any(delta!=0,axis=1)|np.any(abs(nd)>1e-8,axis=1))
                frames[channel['frameIndex']]=[{'index':int(i),'vertex':dict(zip('xyz',map(float,delta[i]))),
                    'normal':dict(zip('xyz',map(float,nd[i]))),'tangent':dict.fromkeys('xyz',0.)} for i in selected]
            verts=[]
            for index,frame in enumerate(shapes['shapes']):
                if index not in frames:raise ValueError('Unmapped native shape frame')
                entries=frames[index];frame.update(firstVertex=len(verts),vertexCount=len(entries),hasNormals=True,hasTangents=False);verts.extend(entries)
            shapes['vertices']=verts
            aabb={'m_Center':dict(zip('xyz',map(float,(low+high)/2))),
                  'm_Extent':dict(zip('xyz',map(float,(high-low)*.6+.001)))}
            mesh['m_LocalAABB']=aabb;bounds[obj.path_id]=aabb;obj.save_typetree(mesh);changed.append(name)
        for obj in env.objects:
            if obj.type.name!='SkinnedMeshRenderer':continue
            tree=obj.read_typetree();mesh_id=tree['m_Mesh']['m_PathID']
            if mesh_id not in bounds:continue
            name=next(n for n,(o,t) in table.items() if o.path_id==mesh_id)
            tree['m_AABB']=bounds[mesh_id]
            tree['m_BlendShapeWeights']=[float(contract['parts'][name]['defaults'][c['name']]*100) for c in table[name][1]['m_Shapes']['channels']]
            obj.save_typetree(tree)
    bundle,=env.files.values();asset,=bundle.files.values();cab='CAB-'+hashlib.sha256(f'{args.guid}:{args.version}'.encode()).hexdigest()[:32];bundle.files={cab:asset}
    payload=bundle.save(packer='lz4');package=stage/(args.slug+'.zipmod');bundle_path=f'chara/scripttoblender/{args.slug}.unity3d'
    manifest_xml=ET.Element('manifest',{'schema-ver':'1'})
    for k,v in dict(guid=args.guid,name=args.name,version=args.version,author='ScriptToBlender',description='Complete authored head geometry; native game materials; runtime pending',game='Koikatsu').items():ET.SubElement(manifest_xml,k).text=v
    if transfer:
        package=stage/(args.slug+'.unity3d')
        package.write_bytes(payload)
        (stage/'manifest.xml').write_bytes(ET.tostring(manifest_xml,encoding='utf-8',xml_declaration=True))
        (stage/'registration.csv').write_bytes(registration(args.game,bundle_path,args))
        checked_env=UnityPy.load(package.read_bytes())
    else:
        with zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as archive:
            # Koikatsu's old Mono XML reader rejects the Python alias "utf8".
            archive.writestr('manifest.xml',ET.tostring(manifest_xml,encoding='utf-8',xml_declaration=True))
            archive.writestr('abdata/'+bundle_path,payload)
            archive.writestr(f'abdata/list/characustom/scripttoblender/{args.slug}.csv',registration(args.game,bundle_path,args))
        with zipfile.ZipFile(package) as archive:
            if archive.testzip():raise ValueError('Invalid zipmod CRC')
            declaration=archive.read('manifest.xml').split(b'?>',1)[0].lower()
            if b"encoding='utf-8'" not in declaration and b'encoding="utf-8"' not in declaration:
                raise ValueError('Manifest must use the old-Mono-compatible utf-8 encoding name')
            checked_env=UnityPy.load(archive.read('abdata/'+bundle_path))
    validation,replay=verify(checked_env,contract,matrix,translation,original_bindings)
    validation['interfaces']=verify_interfaces(checked_env,UnityPy.load(str(stock)),contract)
    save(stage/'package_validation.json',validation);save(stage/'package_replay.json',replay)
    save(stage/'export_policy.json',{'authored':sorted(REQUIRED),'stock_only':STOCK_ONLY,
        'matrix':matrix.tolist(),'translation':translation.tolist(),'placement_fit_p95':residual,
        'placement_note':'one common assembly transform, not per-part neutral subtraction; skinning and live character sliders still need game validation',
        'materials':contract['material_policy']})
    if any(digest(Path(p))!=h for p,h in hashes.items()):raise ValueError('Build input changed')
    save(stage/'package_report.json',{'scope':'complete_authored_head_geometry','components':changed,
        'shape_channels':sum(len(p['shapes']) for p in contract['parts'].values()),'input_sha256':hashes,
        'source_geometry_verified':True,'package_geometry_verified':True,'package_visual_review':'pending',
        'game_tested':False,'maker_tested':False,'guid':args.guid,'id':args.id,'version':args.version,
        'geometry_cache_hit':hit,'package_sha256':digest(package),'material_policy':contract['material_policy'],
        'code_sha256':{p.name:digest(p) for p in [Path(__file__),root/'tools/build_kk_native_head.py',root/'tools/export_kk_native_head_face.py']}})
    # Automatic replay is mandatory even for a mouth-only authoring change.
    subprocess.run([str(args.blender),'-b','--python-exit-code','1','-P',
        str(root/'tools/render_kk_native_package_replay.py'),'--','--package-dir',str(stage)],check=True)

    if transfer and not hit:
        import tempfile
        cache.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
            candidate=Path(tmp)/'entry'
            candidate.mkdir()
            (candidate/'mesh.unity3d').write_bytes(payload)
            save(candidate/'index.json',dict(key=key,sha256=digest(package),components=changed))
            try:
                candidate.rename(cache)
            except FileExistsError:
                pass
