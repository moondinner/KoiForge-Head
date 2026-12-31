"""Match controller PtnSet indices to the exported catalog using channel names."""
import json
import os
import sys
from pathlib import Path

import UnityPy
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'output/kk_runtime_interface'
env = UnityPy.load(str(Path(os.environ['KK_GAME'])/'abdata/chara/bo_head_00.unity3d'))
objects = {obj.path_id:obj for obj in env.objects}
controller = next(obj.read_typetree() for obj in env.objects if obj.type.name=='MonoBehaviour' and 'EyebrowCtrl' in obj.read_typetree())
catalog = json.loads((ROOT/'output/kk_blendshapes_v36/source_manifest.json').read_text(encoding='utf-8'))['patterns']
records = []
for family,field in [('Eyebrow','EyebrowCtrl'),('Mouth','MouthCtrl')]:
    patterns = [pattern for pattern in catalog if pattern['type']==family]
    targets = []
    for target in controller[field]['FBSTarget']:
        target_object = objects[target['ObjTarget']['m_PathID']]
        renderer = target_object.read_typetree()
        if target_object.type.name=='GameObject':
            components = [objects[entry['component']['m_PathID']] for entry in renderer['m_Component']]
            renderer = next(component.read_typetree() for component in components if component.type.name=='SkinnedMeshRenderer')
        mesh = objects[renderer['m_Mesh']['m_PathID']].read_typetree()
        channels = [channel['name'] for channel in mesh['m_Shapes']['channels']]
        targets.append(dict(mesh=mesh['m_Name'],pairs=[dict(index=index,close=channels[pair['Close']] if pair['Close']>=0 else None,open=channels[pair['Open']] if pair['Open']>=0 else None) for index,pair in enumerate(target['PtnSet'])]))
    count = len(targets[0]['pairs'])
    assert all(len(target['pairs'])==count for target in targets)
    for index in range(count):
        pattern = patterns[index] if index<len(patterns) else None
        names = set(pattern['blendShapeName']) if pattern else set()
        expected = [target['pairs'][index] for target in targets]
        matches = [pair['open'] in names or pair['close'] in names for pair in expected]
        records.append(dict(family=family,index=index,name=pattern['patternName'] if pattern else None,all_targets_have_exported_endpoint=all(matches),targets=expected))
mouth_records = [row for row in records if row['family']=='Mouth']
mouth_export = [row for row in catalog if row['type']=='Mouth']
endpoint_candidates = []
for index,pattern in enumerate(mouth_export):
    channels = {name for name in pattern['blendShapeName'] if name.startswith('kuti_face.')}
    candidates = []
    for row in mouth_records:
        pair = row['targets'][0]
        for endpoint in ['close','open']:
            if pair[endpoint] in channels:
                candidates.append(dict(runtime_pattern=row['index'],endpoint=endpoint,channel=pair[endpoint]))
    endpoint_candidates.append(dict(export_index=index,name=pattern['patternName'],candidates=candidates))
all_channels = {name for row in mouth_export for name in row['blendShapeName'] if name.startswith('kuti_face.')}
missing = [dict(runtime_pattern=row['index'],endpoint=endpoint,channel=row['targets'][0][endpoint]) for row in mouth_records for endpoint in ['close','open'] if row['targets'][0][endpoint] not in all_channels]
for row in mouth_records:
    row['export_name_at_same_index_unverified'] = row.pop('name')
(OUT/'pattern_bindings.json').write_text(json.dumps(dict(bundle='bo_head_00.unity3d',scope='static controller index versus exported channel endpoint matching, game invocation pending',rows=records,mouth_export_endpoint_candidates=endpoint_candidates,mouth_runtime_endpoints_missing_from_export=missing,eyebrow_controller={key:value for key,value in controller['EyebrowCtrl'].items() if key!='FBSTarget'}),ensure_ascii=False,indent=2),encoding='utf-8')
print('Matched',sum(record['all_targets_have_exported_endpoint'] for record in records),'of',len(records),'rows')
