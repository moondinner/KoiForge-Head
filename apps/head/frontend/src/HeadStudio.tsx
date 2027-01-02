import {useEffect,useState} from 'react'
import {Send, ArrowUpRight, Box, Check, ChevronRight, CircleAlert, LoaderCircle, ScanFace, ZoomIn} from 'lucide-react'
import ResultFolder from './ResultFolder'
import type {Api,Asset,Pilot} from './api'

const titles={fit:'制作灰模',full:'制作完整头部'}
type Mode=keyof typeof titles
type Task={mode:Mode|'read',state:'running'|'done'|'error'|'cancelled',label:string,cancel:boolean,task:string,release?:string,part?:string}
type Result={run:string,mode:'fit'|'full',model:string,manifest:string,parameters:string,summary:string[],created:string,previews:Asset[],package?:string}
type Plan={
  ready:boolean,reason?:string,route?:string,full?:boolean,token?:string,release?:string,version?:string,
  fitUrl?:string,fullUrl?:string,results:Result[],warnings:string[],task:Task|null
}
type Props={
  api:Api,pilot:Pilot,configured:boolean,choose:(code:string)=>void,
  inspect:(asset:Asset)=>void,update:(pilot:Pilot)=>void
}
const base='role-studio/head'
const message=(e:unknown)=>e instanceof Error?e.message:'请求失败，请刷新工作台。'

function Output({result,inspect,request,refresh,subject}:{
  result:Result,inspect:Props['inspect'],request:(action:'folder'|'views'|'handoff'|'package')=>Promise<{message?:string}>,refresh:()=>void,subject:string
}){
  const [index,select]=useState(0)
  const view=result.previews[index]
  const [failed,fail]=useState('')
  const [busy,wait]=useState(false)
  const [error,warn]=useState('')
  const [handing,setHanding]=useState(false)
  const [messageSent,notify]=useState('')
  async function handoff(){
    const model=result.mode==='full'?'完整头部':'原生灰模'
    if(busy||!confirm('将「'+subject+'」的'+model+'复制到共享角色素材库，交给总工作台？本机原件会保留。'))return
    wait(true);setHanding(true);warn('');notify('')
    try{
      const response=await request('handoff')
      if(!response?.message)throw Error('未收到交接回执，请刷新后核对。')
      notify(response.message)
    }catch(e){warn(message(e))}
    finally{wait(false);setHanding(false)}
  }
  const missing=result.mode==='full'&&!result.previews.some(item=>item.label==='正面')
  async function renderViews(){
    wait(true);warn('')
    try{
      await request('views')
      select(0);refresh()
    }catch(e){warn(message(e))}
    finally{wait(false)}
  }
  return <div className="rs-head-output">
    {view&&<div>
      <button className="rs-media rs-head-render" aria-label={'放大'+view.label} onClick={()=>inspect(view)}>
        {failed===view.hash?'预览不可用，请核对本机文件':<><img src={view.preview!} alt={view.label} onError={()=>fail(view.hash)}/><ZoomIn/></>}
      </button>
      <div className="rs-controls">{result.previews.map((item,i)=>
        <button key={item.label} aria-pressed={i===index} onClick={()=>select(i)}>{item.label}</button>)}</div>
    </div>}
    <div className="rs-head-meta">
      <div className="rs-controls"><strong>{result.mode==='fit'?'原生灰模':'完整头部'}</strong><span className="rs-tag">待人工验收</span></div>
      <small>{new Date(result.created).toLocaleString()}</small>
      {result.summary.filter(s=>s.includes('滑杆')).map(s=><p key={s}>{s}</p>)}
      {missing&&<button className="rs-secondary" disabled={busy} onClick={renderViews}>
        {busy?'正在渲染全头预览…':'生成全头预览'}</button>}
      <button className="rs-secondary hw-handoff" disabled={busy} onClick={handoff}>
        <Send/>{handing?'正在交接…':'交给总工作台'}</button>
      {messageSent&&<p role="status">{messageSent}</p>}
      {result.package&&<ResultFolder file={result.package} label="打开 ZIPMOD 和人物卡目录" disabled={busy} open={()=>request('package')}/>}
      <ResultFolder file={result.model} label="打开模型目录" disabled={busy} open={()=>request('folder')}/>
      {error&&<p role="alert">{error}</p>}
      <details><summary>模型、参数和交付记录</summary>
        {[result.model,result.parameters,result.manifest].map(s=><p key={s}><small>{s}</small></p>)}</details>
    </div>
  </div>
}

export default function HeadStudio({api,pilot,configured,choose,inspect,update}:Props){
  const {id,look,revision}=pilot
  const ctx={id,look,revision}
  const search='?'+new URLSearchParams(ctx)
  const [plan,setPlan]=useState<Plan>()
  const [task,setTask]=useState<Task|null>(null)
  const [error,warn]=useState('')
  const [sending,send]=useState(false)
  const [refresh,reload]=useState(0)
  const [selected,select]=useState('')
  const running=task?.state==='running'
  useEffect(()=>{
    let live=true
    async function load(){
      const data:Plan=await api(base+search)
      if(!live)return
      setPlan(data)
      setTask(data.task)
      if(data.release&&!pilot.releases.some(r=>r.id===data.release)){
        const fresh:Pilot=await api('character-pilot?'+new URLSearchParams({id,look}))
        if(live&&fresh.id===id&&fresh.revision===revision&&fresh.look===look)update(fresh)
      }
    }
    load().catch(e=>{if(live)warn(message(e))})
    return ()=>{live=false}
  },[api,search,refresh])
  useEffect(()=>{
    if(!running)return
    let live=true,timer:number
    async function poll(){
      try{
        const current:Task|null=await api(base+'/task'+search)
        if(!live)return
        if(!current)throw Error('任务记录已失效，请刷新工作台。')
        setTask(current)
        if(current.state!=='running'){
          select('');setPlan(undefined);reload(i=>i+1)
          return
        }
        timer=window.setTimeout(poll,1200)
      }catch(e){if(live){warn(message(e));setTask(null)}}
    }
    timer=window.setTimeout(poll,800)
    return ()=>{live=false;clearTimeout(timer)}
  },[api,search,running])
  const inputs=pilot.modules.slice(0,3)
  const firstPortrait=inputs.length===3&&inputs.every(m=>!m.adopted)&&inputs[0].versions.length===1&&
    inputs[0].versions[0].version==='h001'&&inputs[0].versions[0].eligible&&inputs[0].versions[0].files.some(f=>f.slot==='face')
  const [progress,show]=useState('')
  async function completePortrait(){
    if(sending||running||(!inputs[0]?.adopted&&!firstPortrait))return
    const todo=inputs.slice(1).filter(m=>!m.adopted)
    if(!todo.length)return
    const cap=todo.length*5
    if(!confirm(pilot.role+' · '+look+'　制作完整头部？\n'+(firstPortrait?'将采用首版正面头像 h001。':'')+'将向方舟发送头像及派生素材，自动生成并采用'+todo.map(m=>m.name).join('、')+'，最多 '+cap+' 次计费请求。随后启动本机 KK 制作 ZIPMOD 和人物卡。请先关闭游戏和工作室，素材准备期间保持本页打开。'))return
    send(true);warn('')
    let current=pilot,remaining=cap
    try{
      if(firstPortrait)current=await api('character-pilot/select',{...ctx,part:inputs[0].name,version:'h001'})
      for(const m of todo){
        const context={id,look,revision:current.revision,part:m.code}
        show('正在准备'+m.name)
        const payload={...context,intent:'generate',uploads:{},manual:false}
        const quote=await api('material-studio/plan',payload)
        if(!quote.token||!Number.isInteger(quote.paid)||quote.paid<0||quote.paid>remaining)throw Error(quote.blocked||'生成预算变化，已停止')
        remaining-=quote.paid
        let job=await api('material-studio/start',{...payload,token:quote.token,confirmed:quote.paid})
        const run=job.id
        while(job.state==='running'){
          show(job.message)
          await new Promise(resolve=>setTimeout(resolve,1200))
          job=(await api('material-studio/status?'+new URLSearchParams(context))).task
          if(!job||job.id!==run)throw Error('素材任务已变化，已停止')
        }
        if(job.state!=='done'||job.incomplete||!job.version?.startsWith('h')||job.message.includes('需复核'))throw Error(job.message||'请核对素材')
        current=await api('character-pilot/select',{id,look,revision:current.revision,part:m.name,version:job.version})
      }
      const pins={id,look,revision:current.revision}
      const fresh:Plan=await api(base+'?'+new URLSearchParams(pins))
      if(!fresh.full||!fresh.token)throw Error(fresh.reason||'素材尚未齐备')
      await api(base+'/start',{...pins,mode:'full',token:fresh.token})
      update(current)
    }catch(e){
      if(current!==pilot){alert(message(e));update(current)}
      else warn(message(e))
    }finally{send(false);show('')}
  }
  const start=async(mode:Mode)=>{
    if(!plan?.ready||sending||running)return
    const pins=inputs.filter(m=>m.adopted).map(m=>m.name+' '+m.adopted).join(' · ')
    const notice=plan.release?'复用发布 '+plan.release:'将在本机发布所选头部素材'
    if(!confirm(pilot.role+' · '+look+'　'+titles[mode]+'？\n'+pins+'\n'+notice+'，由 '+plan.route+' 在本机读取。'+
       '制作时会自动检查素材版本，不会发起在线生成。'+(mode==='full'?'请先关闭游戏和工作室。随后将自动启动 KK 校色并保存 ZIPMOD 和人物卡。':'')))return
    send(true);warn('')
    try{
      const next:Task=await api(base+'/start',{...ctx,mode,token:plan.token})
      setTask(next)
      if(next.state!=='running')reload(n=>n+1)
    }catch(e){warn(message(e))}finally{send(false)}
  }
  const stop=async()=>{
    if(!task||!running||!confirm('停止本次头壳任务？已发布的素材会保留。'))return
    send(true)
    try{await api(base+'/cancel?task='+task.task,ctx)}
    catch(e){warn(message(e))}finally{send(false)}
  }
  const result=plan?.results.find(r=>r.run===selected)??plan?.results[0]
  return <section className="rs-head hw-maker" aria-label="头壳与五官">
    <div className="hw-setup">
      <div className="rs-row"><h2><ScanFace/>头壳与五官</h2>
        {plan?.route&&<small>{plan.route}</small>}
        {plan&&<span className={'rs-tag'+(plan.ready?' is-ready':'')}>{plan.ready?<><Check/>{plan.release?'已发布':plan.full?'输入齐备':'灰模可用'}</>:'待核对'}</span>}
      </div>
      <div className="rs-head-pins">{inputs.map((m,i)=>{
        const files=m.versions.find(v=>v.version===m.adopted)?.files
        const sample=files?.find(f=>f.preview&&f.slot===['face','bald','iris'][i])??
          (m.code==='00'?undefined:files?.find(f=>f.preview))
        return <button key={m.code} onClick={()=>choose(m.code)} aria-label={'选择'+m.name}>
          <span className="rs-media">{sample?.preview?<img src={sample.preview} alt=""/>:<ScanFace/>}</span>
          <span><strong>{m.name}</strong><small>{m.adopted|| (i===2?'完整头部需要':'去选版')}</small></span><ChevronRight/>
        </button>
      })}</div>
      {!plan&&!error&&!task&&<p role="status">正在核对当前造型的头部版本…</p>}
      {error&&<div className="rs-row"><p role="alert">{error}</p>
        {!plan&&<button className="rs-secondary" onClick={()=>{warn('');reload(i=>i+1)}}>重新核对</button>}
      </div>}
      {plan?.reason&&!firstPortrait&&<div className="rs-note"><CircleAlert/>{plan.reason}</div>}
      {plan?.ready&&<>
        <p>{!configured?'本机制作环境未就绪，请检查头壳工作台安装。':plan.release?
          '已固定头部输入，可直接制作或打开蓝图精调。':'首次制作会在本机自动发布并读取所选头部素材。'}
          {configured&&plan.full&&' K0.5 将自动导出 ZIPMOD 和配套人物卡。'}</p>
        {!running&&configured&&<div className="rs-controls rs-head-actions">
          {(['fit','full'] as const).filter(mode=>mode==='fit'||plan.full).map(mode=><button key={mode} disabled={sending}
            className={mode==='fit'?'rs-action':'rs-secondary'} onClick={()=>start(mode)}>
            {mode==='fit'&&<Box/>}{titles[mode]}</button>)}
        </div>}
      </>}
      {configured&&plan&&!plan.full&&(firstPortrait||inputs[0]?.adopted)&&!running&&inputs.slice(1).some(m=>!m.adopted)&&
        <button className="rs-action" disabled={sending} onClick={completePortrait}>{progress||titles.full}</button>}
      {task&&<div className={'rs-row rs-head-progress'+(task.state==='error'?' rs-note':'')} role="status">
        <span>{running&&<LoaderCircle/>}{task.mode==='read'?'读取素材':titles[task.mode]}　{task.label}</span>
        {task.part==='01'&&<button className="rs-secondary" onClick={()=>choose('01')}>核对光头分区<ChevronRight/></button>}
        {running&&<button disabled={sending||task.cancel} onClick={stop}>{task.cancel?'正在停止':'停止任务'}</button>}
      </div>}
      {plan?.release&&<div className="rs-row">
        <small>发布 {plan.release}　·　K0 {plan.version}</small>
        {configured&&!running&&<div className="rs-controls">{[plan.fitUrl,plan.fullUrl].map((url,i)=>url&&
          <a key={url} href={url} className="rs-link" target="_blank" rel="noreferrer">{i?'完整头部精调':'灰模精调'}<ArrowUpRight/></a>)}</div>}
      </div>}
      {plan?.warnings.map(w=><p key={w} role="alert">{w}</p>)}
    </div>
    <div className="hw-result">
      {plan&&plan.results.length>1&&<div className="rs-controls">{plan.results.map(r=>
        <button key={r.run} aria-pressed={r===result} onClick={()=>select(r.run)}>{r.mode==='fit'?'查看灰模':'查看完整头部'}</button>)}</div>}
      {result?<Output key={result.run} result={result} inspect={inspect} subject={pilot.role+" · "+look} request={action=>api(base+'/'+action,{...ctx,run:result.run})}
        refresh={()=>reload(i=>i+1)}/>:
        plan&&<div className="rs-blank"><ScanFace/>{running?'制作完成后将在这里显示预览。':'当前造型和素材版本暂无头壳结果。'}</div>}
    </div>
  </section>
}
