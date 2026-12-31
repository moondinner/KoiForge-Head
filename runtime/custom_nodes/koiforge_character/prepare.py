from .studio_ark import BODY_QUAD_SIZE
from .library import *
from .drafts import local_drafts,iris_crop

def edit_size(im):
    ratio=max(.25,min(4,im.width/im.height))
    x=round(math.sqrt(4194304*ratio)/16)*16
    y=math.floor(4194304/x/16)*16
    return str(x)+'x'+str(y)
def head(src,bald,mask):
    p=src.branch()
    p.produce('bald',['face'],bald,edit_size(rgb(p.path('face'))))
    size=edit_size(rgb(p.path('bald'))) if p.hash('bald') else '2048x2048'
    p.produce('mask',['bald'],mask,size)
    if p.hash('mask') and p.hash('bald'):
        a=rgb(p.path('bald'));b=rgb(p.path('mask'))
        if abs(a.width*b.height/a.height/b.width-1)>.025:raise ValueError('光头图和分区图宽高比不一致')
    return p
def detail(src,iris,ear,eyelid,mode,closed,drafts,closed_prompt=None):
    p=src.branch()
    if p.hash('bald'):
        strip,box=iris_crop(p)
        p.make('eyeStrip',strip,['bald']+(['mask'] if p.hash('mask') else []))
    local_drafts(p,drafts or not p.hash('ear') and 'ear' not in p.inbox)
    key='irisCalibration' if mode=='双眼校准' else 'iris'
    if key=='iris':
        p.produce(key,['bald'],iris,'2048x2048',['eyeStrip'])
    elif not p.use(key,['bald']):
        # KKM's two-eye calibration is a full-size canvas in the original image frame.
        if not p.hash('eyeStrip'):p.plan(key,['bald','eyeStrip'],iris)
        else:
            p.make('eyeStrip.bounds',dict(box=list(box),source=list(rgb(p.path('bald')).size)),['bald','eyeStrip'])
            crop='irisCalibration.crop'
            if p.produce(crop,['eyeStrip'],iris,edit_size(strip),['eyeStrip']):
                result=rgb(p.path(crop))
                if abs(result.width*strip.height/result.height/strip.width-1)>.02:
                    raise ValueError('双眼裁片比例变化，不能按原坐标回贴')
                blank=Image.new('RGB',rgb(p.path('bald')).size,'white')
                blank.paste(result.resize(strip.size,Image.Resampling.LANCZOS),box)
                p.make(key,blank,['bald',crop,'eyeStrip.bounds'],'按裁片坐标回贴双眼虹膜')
            else:p.plan(key,['bald',crop,'eyeStrip.bounds'],'回贴到光头原画幅')
    if key=='irisCalibration' and p.hash(key):
        a,b=rgb(p.path('bald')),rgb(p.path(key))
        if abs(a.width*b.height/a.height/b.width-1)>.01:raise ValueError('虹膜校准图必须与光头图画幅一致')
    if closed:
        p.produce('closed',['bald'],closed_prompt or PROMPTS['closed'],edit_size(rgb(p.path('bald'))) if p.hash('bald') else '2048x2048')
    else:p.use('closed',['bald'])
    for k,draft in [('ear','earDraft'),('eyelidL','lidDraftL'),('eyelidR','lidDraftR')]:
        size='2048x2048' if k=='ear' or not p.hash(draft) else edit_size(rgb(p.path(draft)))
        p.produce(k,['face','bald','mask'],ear if k=='ear' else eyelid,size,[draft])
        if k=='ear' and p.hash(k):
            ear_image=rgb(p.path(k))
            if ear_image.width!=ear_image.height or ear_image.width<480:raise ValueError('侧耳补绘需要至少 480 像素的方图')
        if p.hash(k) and p.hash(draft):
            a,b=rgb(p.path(k)),rgb(p.path(draft))
            if abs(a.width*b.height/a.height/b.width-1)>.03:p.notes.append(k+' 画幅与底稿不符，请复核')
    return p
def proportions(p,body,manual):
    x,y,r,b=bbox(body);h=b-y;w=r-x
    if manual.strip():
        points=json.loads(manual)
    elif p.use('marks.points',['body']):
        points=read(p.path('marks.points'))
        if points.get('sha256')!=p.hash('body'):raise ValueError('身体标点来自另一张全身图')
        if p.use('marks',['body','marks.points']):return
    else:
        # Only a draft for unmarked characters. Never declare OCR or anthropometric measurements.
        points={k:round(y+h*t) for k,t in [('crown',0),('chin',.166),('hip',.51),('knee',.75),('ankle',.94)]}
        points.update(headWidth=round(.135*w),armSpan=w,wristSpan=round(w*.78),ankleSpan=round(.12*w))
        p.notes.append('身体标点按前景比例起草，须在身体节点修改并复核')
        p.plan('marks.review',['body'],'检查九项身体标点')
    levels=[int(points[k]) for k in ('crown','chin','hip','knee','ankle')]
    if any(i>=j for i,j in zip(levels,levels[1:])) or not 0<=levels[0]<levels[-1]<body.height:raise ValueError('身体高度标点越界或顺序错误')
    for k in ('headWidth','armSpan','wristSpan','ankleSpan'):
        if not 0<float(points[k])<=body.width:raise ValueError('检查跨度 '+k)
    points.update(sha256=p.hash('body'))
    if not p.hash('marks.points'):p.make('marks.points',points,['body'],'手动标点' if manual.strip() else '比例草稿')
    overlay=body.copy();pen=ImageDraw.Draw(overlay)
    for height in levels:pen.line((x,height,r-1,height),fill='#de485a',width=max(2,w//350))
    for k,height in [('headWidth',(levels[0]+levels[1])//2),('armSpan',int(y+h*.23)),('wristSpan',int(y+h*.25)),('ankleSpan',levels[-1])]:
        center=int(points.get('center',(r+x)//2))
        for sign in (-1,1):
            cx=int(center+sign*points[k]/2)
            pen.line((cx,height-12,cx,height+12),fill='#0372b4',width=4)
    p.make('marks',overlay,['body','marks.points'],'标点引导图')
def assemble(p,k,rootkeys):
    names=[k+'.'+n for n in SIDES]
    if not all(name in p.inbox for name in names):return False
    candidate=p.branch()
    if not all(candidate.use(name,rootkeys) for name in names):return False
    p.combine(candidate)
    ims=[rgb(p.path(name)) for name in names]
    width=max(im.width for im in ims);height=max(im.height for im in ims)
    board=Image.new('RGB',(2*width,2*height),'white')
    for i,im in enumerate(ims):board.paste(contain(im,(width,height)),(i%2*width,i//2*height))
    p.make(k,board,names,'四张单视图合成，单图原件保留')
    return True
def quad(p,k,keys,prompt,size,refs):
    if not p.hash(k) and not p.inbox.get(k) and all(p.hash(n) for n in keys) and assemble(p,k,keys):return
    if not p.produce(k,keys,prompt,size,refs):return
    im=rgb(p.path(k))
    for side,img in zip(SIDES,tiles(im)):
        p.make(k+'.'+side,img,[k],'四视图原尺寸分裁')
def body(src,manual,prompt,guide):
    p=src.branch()
    im=rgb(p.path('body'))
    proportions(p,im,manual)
    if guide.strip():
        value=json.loads(guide)
        if not isinstance(value,dict):raise ValueError('服装引导应为 JSON 对象')
        p.make('garment.guide',value,['body','marks.points'],'手动服装标点')
    elif 'garment.guide' in p.inbox and read(p.inbox['garment.guide']):
        p.use('garment.guide',['body','marks.points'])
    p.use('templateCard')
    quad(p,'bodyQuad',['body'],prompt,BODY_QUAD_SIZE,['body'])
    if p.hash('bodyQuad'):
        sheet=rgb(p.path('bodyQuad'))
        tile=contain(im,(sheet.width//2,sheet.height//2))
        sheet.paste(tile,(0,0))
        p.make('bodyQuad.aligned',sheet,['body','bodyQuad'],'全身正面采用原始 T-Pose，其余三面保留')
    return p
def part(src,which,gray,color,include=True):
    p=src.branch()
    if not include:
        p.notes.append(which+' 已手动跳过');return p
    hair=which=='hair'
    base='face' if hair else 'body'
    keys=[base]
    if not hair:
        keys+=['marks','marks.points']+[k for k in ['garment.guide','bodyQuad'] if p.hash(k)]
        if p.hash('garment.guide'):gray+='\n衣裙定位参考 '+json.dumps(read(p.path('garment.guide')),ensure_ascii=False)
        gray+='\n身体像素标点 '+json.dumps({k:v for k,v in read(p.path('marks.points')).items() if k!='sha256'},ensure_ascii=False)
    refs=[base]+(['bodyQuad.aligned'] if not hair and p.hash('bodyQuad.aligned') else [])
    size='2560x1600' if which=='top' else '2048x2048'
    g=which+'.quad';c=which+'.color'
    quad(p,g,keys,gray,size,refs)
    quad(p,c,[base,g],color,size,[g,base])
    model={'hair':'hairFile','top':'topBlend','bottom':'skirtBlend'}[which]
    if p.use(model,[base]):
        if hair:p.notes.append(p.baseline.get('hair','发模需与头部另行配对'))
        p.notes.append(which+' 彩模为导入件，未验证与四视图匹配')
    return p
def footwear(src,shoe_percent,sock_percent):
    p=src.branch();im=rgb(p.path('body'));x,y,r,b=bbox(im)
    for k,portion in [('shoe',shoe_percent),('sock',sock_percent)]:
        h=math.ceil((b-y)*portion/100)
        crop=im.crop((x,b-h,r,b))
        p.make(k+'.crop',crop,['body'],'前景底部 %g%%'%portion)
        if not p.use(k,['body']):p.put(k,p.path(k+'.crop'),['body',k+'.crop'],'原图鞋袜参考裁片')
    p.use('footwear.recipe',['body'])
    return p
