import {useEffect,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {ArrowRight,Plus,RefreshCw,ScanFace,Search,UsersRound} from 'lucide-react'
import {api,message,type Asset,type Catalog,type Library,type Route} from './api'
import {Lightbox,Notice,Picture} from './Materials'
import {ArkProvider,ArkButton} from './ArkSettings'
import NewRole from './NewRole'
import Workspace from './Workspace'
import './base.css'
import './ark-settings.css'
import './head-workbench.css'

const home={role:'',look:'',part:''}
function readRoute():Route {
  const query=new URLSearchParams(location.search)
  const role=query.get('role')
  if(!role)return home
  const part=query.get('part')||''
  return {role,look:query.get('look')||'',part:['00','01','02'].includes(part)?part:''}
}

function Gallery({catalog,open,create}:{catalog:Catalog,open:(role:string)=>void,create:()=>void}){
  const [query,search]=useState('')
  const available=catalog.roles.filter(r=>r.pilot)
  const roles=available.filter(r=>r.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  return <main className="rs-page">
    <div className="rs-heading rs-library-heading"><h1>选择角色</h1>
      <label className="rs-search"><Search/><input type="search" aria-label="搜索角色" placeholder="搜索角色"
        value={query} onChange={e=>search(e.target.value)}/></label>
      <button className="rs-action" onClick={create}><Plus/>新建角色</button>
    </div>
    <small>与总工作台共用角色、造型和素材。头壳成果与方舟设置独立保存。</small>
    {available.length<catalog.roles.length&&<Notice>仅登记素材的角色尚未建立造型，暂时无法制作头壳。</Notice>}
    {catalog.issues.map((issue,i)=><Notice key={i}>{issue}</Notice>)}
    <div className="rs-roles">{roles.map(role=>
      <button className="rs-person" key={role.id} aria-label={'打开'+role.name} onClick={()=>open(role.id)}>
        <span className="rs-portrait"><Picture src={role.cover} alt={role.cover?role.name:'待补头像'}/></span>
        <span className="rs-person-info"><span className="rs-name">{role.name}</span>
          <span>{role.materials.length} 项登记素材{role.issues.length?'，需核对':''}</span>
        </span><span className="rs-round"><ArrowRight/></span>
      </button>)}
    </div>
    {!roles.length&&<div className="rs-blank"><UsersRound/>
      {available.length?<><p>找不到这个角色</p><button onClick={()=>search('')}>清除搜索</button></>:
        <p>暂无可制作的角色。点击「新建角色」开始制作。</p>}
    </div>}
  </main>
}

function App(){
  const [route,setRoute]=useState(readRoute)
  const [data,setData]=useState<{catalog:Catalog,library:Library}>()
  const [revision,refresh]=useState(0)
  const [error,warn]=useState('')
  const [image,inspect]=useState<Asset>()
  const [creating,setCreating]=useState(false)
  const role=data?.catalog.roles.find(r=>r.id===route.role)
  const go=(change:Partial<Route>)=>{
    const next={...route,...change}
    const params=new URLSearchParams()
    for(const [k,v] of Object.entries(next))if(v)params.set(k,v)
    history.pushState(null,'',params.size?'/?'+params:'/')
    setRoute(next)
    window.scrollTo(0,0)
  }
  const reload=()=>refresh(n=>n+1)
  useEffect(()=>{
    const pop=()=>{setRoute(readRoute());inspect(undefined);setCreating(false)}
    const restore=(e:PageTransitionEvent)=>{if(e.persisted)reload()}
    window.addEventListener('popstate',pop)
    window.addEventListener('pageshow',restore)
    return ()=>{window.removeEventListener('popstate',pop);window.removeEventListener('pageshow',restore)}
  },[])
  useEffect(()=>{
    let live=true
    setData(undefined);warn('');inspect(undefined)
    Promise.all([api('role-studio'),api('library')]).then(([catalog,library])=>{
      if(library.edition!=='head')throw Error('当前服务不是独立头壳工作台，请使用「头壳制作工作台.cmd」启动。')
      if(live)setData({catalog,library})
    }).catch(e=>{if(live)warn(message(e))})
    return ()=>{live=false}
  },[revision])
  return <ArkProvider api={api} enabled={!!data?.library.configured}>
    <header className="rs-top">
      <div className="rs-branding">
        <a href="/" className="rs-brand" aria-label="头壳工作台首页" title={data?.library.release}><ScanFace/>KoiForge</a>
        <strong className="hw-title">头壳制作工作台</strong>
      </div>
      <div className="rs-utils">
        {route.role&&<button onClick={()=>{go(home);reload()}}><UsersRound/>切换角色</button>}
        {data?.library.configured&&<ArkButton/>}
        <button title="重新读取角色与素材" aria-label="刷新工作台" onClick={reload}><RefreshCw/></button>
      </div>
    </header>
    {data&&!data.library.configured&&<div role="status">本地素材库模式 · 请在新建角色时上传正面头像。方舟和模型制作尚未接入。</div>}
    {error?<main className="rs-page"><p role="alert">{error}</p><button onClick={reload}>重试</button></main>:
      !data?<p className="rs-page" role="status">正在读取角色库…</p>:
      !route.role?<><Gallery catalog={data.catalog} open={id=>go({...home,role:id})} create={()=>setCreating(true)}/>
        {creating&&<NewRole names={data.catalog.roles.map(r=>r.name)} close={()=>setCreating(false)}
          created={(id,portrait)=>{setCreating(false);setData(undefined);reload();go({role:id,part:portrait?'':'00',look:''})}}/>}</>:
      !role?.pilot?<main className="rs-page">
        <Notice>{role?'该角色尚未建立造型。':'当前素材库中找不到该角色。'}请切换角色后重试。</Notice></main>:
      <Workspace key={role.id+'/'+route.look} library={data.library} {...{role,route,go,inspect}}/>}
    {image&&<Lightbox file={image} close={()=>inspect(undefined)}/>}
  </ArkProvider>
}

createRoot(document.getElementById('role-studio')!).render(<App/>)
