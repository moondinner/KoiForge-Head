import {useEffect,useRef,useState} from 'react'
import {ArrowRight,CopyPlus} from 'lucide-react'
import {api,message,type Pilot,type Role,type Route,type Inspect,type Library,type Edit} from './api'
import {Inspector,Notice,Picture,preferred,preview} from './Materials'
import MaterialStudio from './MaterialStudio'
import HeadWorkbench from './HeadWorkbench'

type WorkspaceProps={role:Role,route:Route,go:(change:Partial<Route>)=>void,library:Library,inspect:Inspect}
export default function Workspace({role,route,go,library,inspect}:WorkspaceProps) {
  const [pilot,update]=useState<Pilot>()
  const [error,warn]=useState('')
  const [busy,wait]=useState(false)
  const live=useRef(true)
  const pending=useRef(false)
  const {look,part}=route
  useEffect(()=>{
    live.current=true
    if(role.pilot){
      const params=new URLSearchParams({id:role.id})
      if(look)params.set('look',look)
      api('character-pilot?'+params).then((result:Pilot)=>{
        if(result.id!==role.id || result.role!==role.name || (look&&result.look!==look))
          throw Error('工作区或角色已变化，请刷新工作台。')
        if(live.current)update(result)
      }).catch(e=>{if(live.current)warn(message(e))})
    }
    return ()=>{live.current=false}
  },[role,look,api])
  const edit:Edit=async (action,params={})=>{
    if(!pilot||pending.current)return
    if(action==='select'){
      const version=params.version||pilot.modules.find(m=>m.name===params.part)?.adopted
      const scope=version?.startsWith('h')?'仅更新头壳工作台的选版。':'这会同步更新总工作台的造型选版。'
      const choice=params.version?'采用 '+params.part+' '+params.version:'取消采用'+params.part
      if(!confirm('确认在「'+pilot.look+'」'+choice+'？'+scope))return
    }
    if(action==='look'){
      const name=prompt('输入新造型名称，将复制当前采用的版本。')?.trim()
      if(!name)return
      params={name}
    }
    pending.current=true;wait(true);warn('')
    try{
      const {id,look,revision}=pilot
      const data=await api('character-pilot/'+action,{id,look,revision,...params})
      if(!live.current)return
      if(action==='look')go({look:data.look})
      else update(data)
    }catch(e){
      if(live.current){warn(message(e));window.scrollTo(0,0)}
    }finally{pending.current=false;if(live.current)wait(false)}
  }
  const choose=(code:string)=>go({part:code})
  const panel=(code:string,view:(version:string)=>void)=>{
    if(!pilot)return null
    const current=pilot
    async function finished(version?:string){
      const {id,look,revision}=current
      try {
        const data:Pilot=await api('character-pilot?'+new URLSearchParams({id,look}))
        if(!live.current||data.id!==id||data.look!==look)return
        // A late result must never replace another choice made while the worker was running.
        update(old=>old?.revision===revision?data:old)
        if(version&&data.revision===revision)view?.(version)
      } catch(e){if(live.current)warn(message(e))}
    }
    return <MaterialStudio key={code+pilot.revision} api={api} pilot={pilot} code={code}
      configured={library.configured} finished={finished}/>
  }
  const raw=pilot?.modules[0]
  const ref=raw?.versions.length?preferred(raw)?.files.find(f=>f.slot==='face'):
    role.materials.find(f=>f.kind==='original'&&/(^|\/)face\.[^.]+$/.test(f.path))
  const needsOriginal=!!pilot && !raw?.adopted
  const issues=pilot?.issues.filter(issue=>{
    const m=pilot.modules.find(m=>m.name+' · '+m.hint===issue)
    if(!m)return true
    return !!m.adopted||!m.versions.length||
      !(m.status==='可采用'||(needsOriginal&&m.versions.every(v=>v.reason==='请先采用原图')))
  }) || []
  if(!pilot)return <main className="rs-page">
    {error?<><p role="alert">{error}</p>{look?<button onClick={()=>go({look:'',part:''})}>回到默认造型</button>:
      <button onClick={()=>location.reload()}>重新读取</button>}</>:<p>正在校验造型与素材版本…</p>}
  </main>
  const lookControl=pilot&&<div className="rs-look">
    <select aria-label="切换造型" value={pilot.look} onChange={e=>go({look:e.target.value,part})}>
      {pilot.looks.map(n=><option key={n}>{n}</option>)}
    </select>
    <button aria-label="复制造型" title="复制造型" onClick={()=>edit('look')}><CopyPlus/></button>
  </div>
  const notices=<>
    {error&&<p role="alert">{error}　请刷新后重新核对。</p>}
    {role.issues.map((issue,i)=><Notice key={i}>{issue}</Notice>)}
    {!!issues.length && <details className="rs-panel">
      <summary>待核对事项（{issues.length}）</summary>
      {issues.map((issue,i)=><p key={i}>{issue}</p>)}
    </details>}
    {pilot?.correction&&<div className="rs-row rs-note">
      <span>{pilot.correction.note}</span>
      <button className="rs-secondary" onClick={()=>go({look:pilot.correction!.look})}>
        切换到{pilot.correction.look}<ArrowRight/>
      </button>
    </div>}
  </>
  const input=pilot.modules.slice(0,3).find(m=>m.code===part)
  return <HeadWorkbench {...{api,pilot,inspect,choose,update,lookControl,notices,busy}}
    configured={library.configured}
    portrait={ref?.preview&&<button aria-label="放大头像参考图" onClick={()=>inspect(ref)}>
      <Picture src={preview(ref)} alt="头像参考图"/></button>}
    input={input?.code}>
    {input&&<Inspector key={input.code} part={input} {...{inspect,edit,panel}}/>}
  </HeadWorkbench>
}
