"""Reconstruct all native mouth modes and validate the supported endpoint recipes."""
import json
import math
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kk_mouth_adapter import classify_pair,resolve_pair,resolve_state,effective_open_rate,MOUTH_DEFAULTS
OUT = ROOT/'output/KK_mouth_mapping_v46'
OUT.mkdir(exist_ok=True)
binding = json.loads((ROOT/'output/kk_runtime_interface/pattern_bindings.json').read_text(encoding='utf-8'))
export = json.loads((ROOT/'output/kk_blendshapes_v36/source_manifest.json').read_text(encoding='utf-8'))['patterns']
export = [row for row in export if row['type']=='Mouth']
channel_names = {}
for index,row in enumerate(export):
    for name in row['blendShapeName']:
        if name.startswith('kuti_face.'):
            channel_names.setdefault(name,[]).append(dict(export_index=index,name=row['patternName']))
rows = []
for native in [row for row in binding['rows'] if row['family']=='Mouth']:
    pair = native['targets'][0]
    recipe = classify_pair(pair['close'],pair['open'])
    rows.append(dict(runtime_pattern=native['index'],close=pair['close'],open=pair['open'],close_export_matches=channel_names.get(pair['close'],[]),open_export_matches=channel_names.get(pair['open'],[]),recipe=recipe,targets=native['targets'],game_validation='pending'))
assert len(rows)==43
assert {row['runtime_pattern'] for row in rows}==set(range(43))
supported = [row for row in rows if row['recipe']['status']=='local_candidate']
assert [row['runtime_pattern'] for row in supported]==[0]+list(range(25,37))
checks = []
for row in rows:
    for rate in [0.,.25,.5,.75,1.]:
        result = resolve_state(rows,row['runtime_pattern'],rate)
        assert set(result['controls'])==set(MOUTH_DEFAULTS)
        assert all(0<=value<=1 for value in result['controls'].values())
        recipe = result['recipe']
        if recipe['kind']=='phoneme':
            assert result['controls'][recipe['vowel']]==rate
            assert result['controls']['N']==1-rate
        if recipe['kind']=='closed_phoneme':
            assert result['controls']['N']==1
        checks.append(dict(state=row['runtime_pattern'],rate=rate,status=result['status']))
for state in [-1,43,999,None,'25',True]:
    assert resolve_state(rows,state,.5)['status']=='unknown_native_state'
assert effective_open_rate(0,.6,.5)==.3
assert effective_open_rate(0,.6,.5,fixed_rate=.8)==.8
assert math.isclose(effective_open_rate(.1,.9,.5,corrected_max=.5),.3)
assert resolve_state(rows,35,0)['controls']==resolve_state(rows,35,1)['controls']
assert resolve_state(rows,36,0)['controls']==resolve_state(rows,36,1)['controls']
report = dict(source='local bo_head_00 PtnSet and Assembly-CSharp static input semantics',model='output/KK_brows_baked_v45/head_KK_brows_baked_v45.blend',native_mouth_modes=43,exported_mouth_entries=len(export),supported_local_candidate_modes=len(supported),remaining_native_pairs=43-len(supported),rows=rows,local_formula_checks=checks,invalid_state_cases=6,blend_between_native_states='pending',game_validation='pending')
(OUT/'mouth_catalog.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
