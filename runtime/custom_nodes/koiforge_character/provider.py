from .studio_ark import check_output_size, http_failure
"""Optional manual paid mode for this graph. No credentials or requests in offline mode."""
from .studio_ark import require_key
import base64,io,json,urllib.request,urllib.error
from PIL import Image
from .library import read,write,fingerprint,raw_bytes,rgb,cache_file,sha
def _request(payload,token):
    request=urllib.request.Request('https://ark.cn-beijing.volces.com/api/v3/images/generations',
             data=json.dumps(payload,ensure_ascii=False).encode('utf8'),
             headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method='POST')
    class Direct(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    with urllib.request.build_opener(Direct).open(request,timeout=240) as r:
        response=json.load(r)
    return base64.b64decode(response['data'][0]['b64_json'],validate=True)
def generate(p,slot,prompt,size,deps,refs):
    opt=p.settings
    if not opt.get('generate') or not opt.get('cap') or not opt.get('batch'):return False
    if not opt['model'].startswith('doubao-seedream-'):raise ValueError('请填写方舟 Seedream 模型 ID')
    if any(not p.hash(k) for k in refs):return False
    session=p.root/'_requests'/fingerprint([p.name,opt['batch']])
    session.mkdir(parents=True,exist_ok=True)
    policy=dict(pair=p.pair,model=opt['model'],cap=opt['cap'])
    meta=session/'budget.json'
    if not meta.exists():
        with meta.open('x',encoding='utf8') as f:json.dump(policy,f)
    if read(meta)!=policy:raise ValueError('该批次绑定的角色、模型或上限已变化，未发送请求')
    recipe=dict(slot=slot,model=opt['model'],inputs=p.parents(refs),prompt=prompt,size=size)
    digest=fingerprint(recipe)
    saved=session/(digest+'.json')
    if saved.exists():
        item=read(saved)
        f=p.root/'_objects'/(item['sha256']+'.png')
        if sha(f)!=item['sha256']:raise ValueError('生成缓存不一致')
        p.put(slot,f,deps,'方舟缓存 '+digest[:12]);return True
    check_output_size(opt['model'],size)
    images=['data:image/png;base64,'+base64.b64encode(raw_bytes(rgb(p.path(k)))).decode() for k in refs]
    payload=dict(model=opt['model'],prompt=prompt,image=images if len(images)>1 else images[0],
                 size=size,response_format='b64_json',watermark=False,output_format='png')
    # One immutable ticket per attempt, even if the connection breaks.
    for i in range(opt['cap']):
        ticket=session/(str(i)+'.request')
        if ticket.exists():
            if read(ticket)['digest']==digest:
                p.notes.append(slot+' 已尝试，不会自动重试');return False
            continue
        token=require_key()
        try:
            with ticket.open('x',encoding='utf8') as f:json.dump(dict(digest=digest,**recipe),f,ensure_ascii=False)
            break
        except FileExistsError:
            if read(ticket)['digest']==digest:
                p.notes.append(slot+' 已尝试，不会自动重试');return False
    else:
        p.notes.append('已到本批次上限，余项列入待办');return False
    try:
        result=_request(payload,token)
        with Image.open(io.BytesIO(result)) as im:
            if im.format!='PNG' or min(im.size)<128:raise ValueError('格式或尺寸异常')
            im.verify()
    except urllib.error.HTTPError as e:
        raise RuntimeError(http_failure(e)) from None
    except Exception as e:
        raise RuntimeError(slot+' 单次调用未完成，已计入批次且未重试。'+type(e).__name__) from None
    dest=cache_file(p.root/'_objects',result,'.png')
    write(saved,dict(sha256=sha(dest),recipe=recipe))
    p.put(slot,dest,deps,'方舟缓存 '+digest[:12])
    return True
