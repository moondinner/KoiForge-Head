import {useEffect, useRef, useState} from 'react'
import {Check, CircleAlert, FolderOpen, ImagePlus, RefreshCw, Save, Sparkles, Upload, X, ZoomIn} from 'lucide-react'
import {PORTRAIT_LABEL,type Api,type Pilot} from './api'
import {ArkNotice} from './ArkSettings'
import './material-studio.css'

type Props = {api:Api,pilot:Pilot,code:string,configured:boolean,finished:(version?:string)=>void}
type Slot = {label:string,source:string,preview:string|null,saved?:Receipt}
type Receipt = {token:string,name:string,preview:string}
type Uploads = Record<string,Receipt>
type Task = {
  id:string,state:'running'|'done'|'failed'|'cancelled',message:string,progress:number,
  version?:string,path?:string,incomplete?:boolean
}
type Setup = {
  slots:Slot[],subtitle:string,blocked:string,canPay:boolean,attempted:boolean,interrupted:boolean,
  manualFolder:string,task:Task|null
}
type Intent='local'|'generate'|'regenerate'
type Plan = {paid:number,missing:string[],reused:string[],token:string,retry:boolean}
const base='material-studio'
const failure=(e:unknown)=>e instanceof Error&&!(e instanceof TypeError)?e.message:'无法连接启动器，请检查本机服务。'

function restore(key:string):Uploads {
  try {
    const items:Uploads=JSON.parse(sessionStorage.getItem(key)||'{}')
    return Object.fromEntries(Object.entries(items).filter(([,f])=>
      f&&typeof f.token==='string'&&typeof f.name==='string'&&typeof f.preview==='string'&&
      new URL(f.preview,location.href).origin===location.origin))
  } catch { return {} }
}

type SlotProps = {
  slot:Slot,query:string,file?:Receipt,locked:boolean,
  change:(file?:Receipt)=>void,busy:(uploading:boolean)=>void
}
function ImageSlot({slot,query,file,locked,change,busy}:SlotProps) {
  const {label,saved}=slot
  const reused=!!file&&file.token===saved?.token
  const input=useRef<HTMLInputElement>(null)
  const [drag,setDrag]=useState(false)
  const [error,warn]=useState('')
  const [sending,setSending]=useState(false)
  const [failed,setFailed]=useState('')
  const modal=useRef<HTMLDialogElement>(null)
  const preview=file?.preview||slot.preview
  const readable=preview&&preview!==failed
  const current=useRef<AbortController|null>(null)
  useEffect(()=>()=>current.current?.abort(),[])
  async function upload(files:FileList|null){
    if(!files?.length||locked||current.current)return
    if(files.length!==1)return warn('每个位置只能上传一张图片。')
    const image=files[0]
    if(!/\.(jpe?g|webp|png)$/i.test(image.name)||!image.size||image.size>16*1024*1024){
      return warn('请上传 16 MiB 以内的 PNG、JPG 或 WebP 图片。')
    }
    const controller=current.current=new AbortController()
    warn('')
    busy(true)
    setSending(true)
    try{
      const args=new URLSearchParams({label,name:image.name})
      const response=await fetch('/api/'+base+'/upload'+query+'&'+args,{
        method:'POST',headers:{'X-KoiForge':'lab','Content-Type':'application/octet-stream'},
        body:image,signal:controller.signal
      })
      const data=await response.json().catch(()=>null)
      if(!response.ok||!data?.token||!data?.preview)throw Error(typeof data?.detail==='string'?data.detail:'上传失败，请检查图片后重试。')
      if(!controller.signal.aborted){
        setFailed('')
        change({token:data.token,name:data.name,preview:data.preview})
      }
    }catch(e){if(!controller.signal.aborted)warn(failure(e))}
    finally{
      if(!controller.signal.aborted){
        current.current=null
        busy(false)
        setSending(false)
      }
    }
  }
  const disabled=locked||sending
  return <div className={'ms-slot'+(drag?' is-drag':'')} data-label={label}
    onDragOver={e=>{e.preventDefault();if(!disabled)setDrag(true)}}
    onDragLeave={e=>{if(!(e.relatedTarget instanceof Node)||!e.currentTarget.contains(e.relatedTarget))setDrag(false)}}
    onDrop={e=>{e.preventDefault();setDrag(false);upload(e.dataTransfer.files)}}>
    <div className="ms-caption">
      <strong>{label}</strong>
      {file?<span className="rs-tag is-ready ms-uploaded"><Check/>{reused?'已复用':'已上传'}</span>:<small>{slot.source}</small>}
    </div>
    <input hidden type="file" ref={input} accept="image/png,image/jpeg,image/webp" disabled={disabled}
      aria-label={'上传'+label} onChange={e=>{upload(e.target.files);e.target.value=''}}/>
    <button className="ms-drop" data-filled={!!readable} disabled={!readable&&disabled}
      aria-label={(readable?'预览':'选择图片 ')+label}
      onClick={()=>readable?modal.current?.showModal():input.current?.click()}>
      {readable?<><img src={preview} alt={label} onError={()=>setFailed(preview)}/><ZoomIn/></>:
        <><ImagePlus/>{sending?'上传中…':preview?'预览不可用':'上传图片或拖入此处'}</>}
    </button>
    {(preview||file)&&<div className="ms-file">
      <small title={file?.name}>{sending?'上传中…':file?.name||''}</small>
      <button disabled={disabled} onClick={()=>input.current?.click()} aria-label={'替换'+label}><Upload/>替换</button>
      {file&&<button disabled={disabled} aria-label={'移除'+label} title={reused?'取消本次复用':'移除本次上传'}
        onClick={()=>{change();warn('')}}><X/></button>}
    </div>}
    {saved&&!reused&&<button className="ms-reuse" disabled={disabled} title={saved.name}
      aria-label="用已采用版" onClick={()=>{setFailed('');warn('');change(saved)}}>
      <img src={saved.preview} alt="" loading="lazy"/>
      <span>用已采用版<small>{saved.name}</small></span>
    </button>}
    {error&&<p role="alert">{error}</p>}
    {readable&&<dialog ref={modal} className="rs-modal" aria-label={'预览'+label}
      onClick={e=>{if(e.target===modal.current)modal.current.close()}}>
      <div className="rs-row"><h2>{label}</h2><button aria-label="关闭预览" onClick={()=>modal.current?.close()}><X/></button></div>
      <div className="rs-original"><img src={preview} alt={label}/></div>
      <small>{file?.name||slot.source}</small>
    </dialog>}
  </div>
}

function Payment({plan,subject,again,cancel,start}:{
  plan:Plan,subject:string,again:boolean,cancel:()=>void,start:()=>void
}){
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{ref.current?.showModal()},[])
  return <dialog ref={ref} aria-label="确认付费生成" className="ms-check" onCancel={cancel}>
    <h2>确认付费生成</h2>
    <small>{subject}</small>
    <div className="ms-quote">
      <strong>{again?'重新生成':'生成'}{plan.missing.join('、')}</strong>
      <span>最多 {plan.paid} 次</span>
    </div>
    {!!plan.reused.length&&<small>沿用已有素材 · {plan.reused.join('、')}</small>}
    <p>确认后将参考图发送给火山方舟，按实际调用计费。已有版本会保留。</p>
    {plan.retry&&<div className="rs-note"><CircleAlert/>此前的请求可能已计费，请先核对方舟用量。</div>}
    <div className="rs-controls">
      <button autoFocus onClick={cancel}>取消</button>
      <button className="rs-action" onClick={start}>确认生成</button>
    </div>
  </dialog>
}

function supplied(code:string, files:Uploads){
  if(code==='01')return !!(files['成品光头']&&files['五官分区'])
  if(code==='02')return !!((files['单虹膜']||files['双眼校准'])&&files['侧耳']&&files['左下眼睑']&&files['右下眼睑'])
  return false
}

export default function MaterialStudio({api,pilot,code,configured,finished}:Props){
  const {id,look,revision}=pilot
  const ctx={id,look,revision,part:code}
  const query='?'+new URLSearchParams(ctx)
  const key='KoiForge.material-studio.uploads'+query
  const [setup,setSetup]=useState<Setup>()
  const [uploads,setUploads]=useState(()=>restore(key))
  const [uploading,count]=useState(0)
  const [task,setTask]=useState<Task|null>(null)
  const [error,warn]=useState('')
  const [pollError,setPollError]=useState('')
  const [attempt,reload]=useState(0)
  const [waiting,wait]=useState('')
  const live=useRef(false)
  const callback=useRef(finished)
  const notified=useRef('')
  const sending=useRef(false)
  const running=task?.state==='running'
  const slots=setup?.slots.filter(s=>code!=='00'||s.label===PORTRAIT_LABEL)||[]
  const selected=slots.flatMap(s=>uploads[s.label]?[[s.label,uploads[s.label].token]]:[])
  const body={...ctx,uploads:Object.fromEntries(selected),manual:false}
  const [review,confirm]=useState<{plan:Plan,body:typeof body & {intent:Intent}}>()
  const locked=!!waiting||running||!!review

  useEffect(()=>{callback.current=finished},[finished])
  useEffect(()=>{
    try{
      if(Object.keys(uploads).length)sessionStorage.setItem(key,JSON.stringify(uploads))
      else sessionStorage.removeItem(key)
    }catch{warn('浏览器无法暂存上传选择，离开此模块后需要重新上传。')}
  },[key,uploads])
  useEffect(()=>{
    live.current=true
    let active=true
    api(base+query).then((data:Setup)=>{
      if(!active)return
      setSetup(data)
      // Restore explicit picks only when the same adopted image is still available.
      setUploads(old=>Object.fromEntries(Object.entries(old).filter(([label,file])=>
        data.slots.some(s=>s.label===label&&(!file.token.startsWith('saved-')||s.saved?.token===file.token)))))
      setTask(data.task)
      // A worker can finish while a different module is open in this same role.
      if(data.task?.state==='done'&&pilot.modules.find(m=>m.code===code)?.versions.some(v=>v.version===data.task?.version)){
        notified.current=data.task.id
      }
    }).catch(e=>{if(active)warn(failure(e))})
    return ()=>{active=false;live.current=false}
  },[api,query,attempt])
  useEffect(()=>{
    if(task?.state==='done'&&task.id!==notified.current){
      notified.current=task.id
      callback.current(task.version)
    }
  },[task])
  useEffect(()=>{
    if(!running||waiting)return
    let active=true,timer:number
    async function poll(){
      try{
        const {task:next}:{task:Task|null}=await api(base+'/status'+query)
        if(!active)return
        if(!next||next.id!==task?.id)throw Error('任务记录已变化，请刷新工作台核对。')
        if(next.state!=='running'){
          const updated:Setup|null=await api(base+query).catch(()=>null)
          if(!active)return
          if(updated)setSetup(updated)
        }
        setPollError('')
        setTask(next)
        if(next.state==='running')timer=window.setTimeout(poll,1200)
      }catch(e){
        if(!active)return
        setPollError(failure(e))
        timer=window.setTimeout(poll,3500)
      }
    }
    timer=window.setTimeout(poll,700)
    return ()=>{active=false;clearTimeout(timer)}
  },[api,query,task?.id,running,waiting,code])

  async function request(action:Intent|'confirm'|'open'|'cancel',target=''){
    if(sending.current)return
    sending.current=true
    wait(action)
    warn('')
    try{
      if(action==='confirm'||action==='generate'||action==='regenerate'||action==='local'){
        let quote=review
        if(action!=='confirm'){
          const payload={...body,intent:action}
          const plan:Plan=await api(base+'/plan',payload)
          if(!live.current)return
          if(!plan.token||!Number.isInteger(plan.paid)||plan.paid<0||plan.paid>24)
            throw Error('无法核对本次制作，请刷新后重试。')
          quote={plan,body:payload}
          if(plan.paid>0){
            confirm(quote)
            return
          }
        }
        if(!quote||(!quote.plan.paid&&action==='confirm'))return
        confirm(undefined)
        const next:Task=await api(base+'/start',{...quote.body,token:quote.plan.token,confirmed:quote.plan.paid})
        if(live.current)setTask(next)
      } else if(action==='cancel'){
        const next:Task=await api(base+'/cancel',{...ctx,task:target})
        if(live.current)setTask(next)
      } else if(action==='open')await api(base+'/open',{...ctx,task:target})
    }catch(e){if(live.current)warn(failure(e))}
    finally{if(live.current){sending.current=false;wait('')}}
  }
  if(!setup)return <section className="rs-panel ms-panel" data-part={code}>
    {error?<div className="rs-row"><p role="alert">{error}</p>
      <button onClick={()=>{warn('');reload(i=>i+1)}}><RefreshCw/>重试</button></div>:<small>正在核对素材…</small>}
  </section>
  const part=pilot.modules.find(m=>m.code===code)
  const ready=supplied(code,uploads)
  const generate=setup.canPay&&!ready
  const complete=part?.versions.some(v=>v.eligible)
  const interrupted=task?.state==='failed'||task?.state==='cancelled'||setup.interrupted
  const retry=interrupted||(!complete&&setup.attempted)
  const again=!!complete&&!retry&&!task?.incomplete
  const intent:Intent=!setup.canPay?'local':generate&&again?'regenerate':'generate'
  const make=code==='01'?'生成光头分区':'生成五官素材'
  const label=code==='00'?'保存原图':ready?'保存素材':retry?'重新尝试':again?'重新生成':selected.length?'补齐缺图':make
  const Icon=generate?retry||again?RefreshCw:Sparkles:Save
  const missingPortrait=code==='00'&&!slots.some(s=>s.preview||uploads[s.label])
  const blocked=setup.blocked||(!configured?'本机制作环境未就绪，请检查头壳工作台安装。':'')
  return <section className="rs-panel ms-panel" data-part={code} aria-label="本次制作">
    <div className="rs-row">
      <h2>本次制作</h2>
      {missingPortrait?<small>请上传一张正面头像。</small>:setup.subtitle&&<small>{setup.subtitle}</small>}
    </div>
      <div className="ms-slots">
        {slots.map(slot=><ImageSlot key={slot.label} slot={slot} query={query} locked={locked}
          file={uploads[slot.label]} busy={on=>count(n=>n+(on?1:-1))}
          change={file=>setUploads(old=>{
            const next={...old}
            if(file)next[slot.label]=file
            else delete next[slot.label]
            return next
          })}/>)}
      </div>
      <small>支持 PNG、JPG 和 WebP，每张不超过 16 MiB。
        {code==='00'?'原图短边至少 320 像素。':code==='02'?'侧耳需为边长至少 480 像素的方图。':
          ''}</small>
    {blocked&&<div className="rs-note"><CircleAlert/>{blocked}</div>}
    {generate&&!blocked&&<ArkNotice/>}
    <div className="ms-tools">
      <small>{generate?
        again?'保留已有版本，付费前会请你确认。':'优先复用已有图片，付费前会请你确认。':
        '本地保存，不产生费用。'}</small>
      {generate&&interrupted&&!blocked&&<button className="ms-draft" disabled={locked||uploading>0}
        title="跳过上次生成缓存，保留手动选图" onClick={()=>request('regenerate')}>重新生成</button>}
      {generate&&selected.length>0&&<button className="ms-draft" disabled={locked||!!blocked||uploading>0}
        onClick={()=>request('local')}>仅保存草稿</button>}
      <button className="rs-action" disabled={locked||!!blocked||uploading>0||missingPortrait}
        onClick={()=>request(intent)}>
        <Icon/>{running?'制作中…':waiting&&waiting!=='open'?'正在处理…':label}
      </button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {running&&pollError&&<p role="alert">{pollError}</p>}
    {task&&<div className="ms-result" data-state={task.state} data-incomplete={task.incomplete} role="status">
      <div>
        <strong>{running?'制作中 '+Math.round(task.progress)+'%':task.state==='failed'?'制作失败':
          task.state==='cancelled'?'已取消':(task.incomplete?'已保存草稿 ':'已保存 ')+(task.version||'')}</strong>
        {running&&<progress value={task.progress} max={100} aria-label="制作进度"/>}
        <p>{task.message.replaceAll('已计入批次','可能已计费').replaceAll('请重新预检','请重试')}</p>
        {task.path&&<small>{task.path}</small>}
      </div>
      {running?<button className="rs-secondary" disabled={!!waiting} onClick={()=>request('cancel',task.id)}>取消任务</button>:
        task.state==='done'&&task.path&&<button className="rs-secondary" disabled={!!waiting}
          onClick={()=>request('open',task.id)}><FolderOpen/>打开目录</button>}
    </div>}
    {review&&<Payment plan={review.plan} subject={[pilot.role,look,part?.name].join(' · ')}
      again={review.body.intent==='regenerate'} cancel={()=>confirm(undefined)} start={()=>request('confirm')}/>}
  </section>
}
