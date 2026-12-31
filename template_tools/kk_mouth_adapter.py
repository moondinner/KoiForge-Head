"""Resolve verified native mouth endpoint pairs to independently authored controls."""
import math

MOUTH_DEFAULTS = {
    'JawOpen':0., 'A':0., 'I':0., 'U':0., 'E':0., 'O':0., 'N':0.,
    'SpeechSize':0., 'MouthCorner.L':0., 'MouthCorner.R':0., 'ReferenceSmile':0.,
}

def unit(value, default=0.):
    try:
        number = float(value)
    except (TypeError,ValueError):
        return default
    return min(1.,max(0.,number)) if math.isfinite(number) else default

def effective_open_rate(open_min, open_max, input_rate, fixed_rate=-1., corrected_max=-1.):
    """Mirror the normalized FBSBase open-rate selection before integer weights."""
    fixed = float(fixed_rate)
    if math.isfinite(fixed) and fixed>=0:
        return unit(fixed)
    correction = float(corrected_max)
    maximum = unit(correction) if math.isfinite(correction) and correction>=0 else unit(open_max)
    minimum = unit(open_min)
    return unit(minimum+(maximum-minimum)*unit(input_rate))

def classify_pair(close_channel, open_channel):
    if close_channel=='kuti_face.f00_def_cl' and open_channel=='kuti_face.f00_def_op':
        return dict(kind='ordinary_open',status='local_candidate')
    for size in ['s','l']:
        closed = f'kuti_face.f00_n_{size}_cl'
        if close_channel==closed:
            for vowel in 'aiueo':
                if open_channel==f'kuti_face.f00_{vowel}_{size}_op':
                    return dict(kind='phoneme',vowel=vowel.upper(),size=0. if size=='s' else 1.,status='local_candidate')
            if open_channel==closed:
                return dict(kind='closed_phoneme',vowel='N',size=0. if size=='s' else 1.,status='local_candidate')
    return dict(kind='unimplemented_pair',status='missing_authored_endpoint_pair')

def resolve_pair(close_channel, open_channel, open_rate):
    """Return a complete mouth-only reset plus resolved input, with explicit status."""
    recipe = classify_pair(close_channel,open_channel)
    controls = MOUTH_DEFAULTS.copy()
    rate = unit(open_rate)
    if recipe['kind']=='ordinary_open':
        controls['JawOpen'] = rate
    elif recipe['kind']=='phoneme':
        controls[recipe['vowel']] = rate
        controls['N'] = 1-rate
        controls['SpeechSize'] = recipe['size']
    elif recipe['kind']=='closed_phoneme':
        controls['N'] = 1.
        controls['SpeechSize'] = recipe['size']
    return dict(status=recipe['status'],recipe=recipe,controls=controls,effective_open_rate=rate)

def resolve_state(rows, state, open_rate):
    """Select by native pattern ID from the extracted table, without ordinal guesses."""
    if isinstance(state,int) and not isinstance(state,bool):
        row = next((row for row in rows if row['runtime_pattern']==state),None)
        if row is not None:
            return resolve_pair(row['close'],row['open'],open_rate)
    return dict(status='unknown_native_state',controls=MOUTH_DEFAULTS.copy(),effective_open_rate=unit(open_rate))

def resolve_with_emotions(rows, emotion_pairs, state, open_rate):
    """Resolve the combined model and reset the batch gate on every route."""
    result = resolve_state(rows,state,open_rate)
    result['controls'].update(KKMouthBatch=0.,KKMouthMode=0,KKMouthOpen=0.)
    if isinstance(state,int) and not isinstance(state,bool):
        pair = emotion_pairs.get(state,emotion_pairs.get(str(state)))
        if pair is not None:
            controls = MOUTH_DEFAULTS.copy()
            controls.update(KKMouthBatch=1.,KKMouthMode=state,KKMouthOpen=unit(open_rate))
            return dict(status='emotion_candidate_visual_pending',recipe=dict(kind='reference_emotion_pair',close=pair[0],open=pair[1]),controls=controls,effective_open_rate=unit(open_rate))
    return result
