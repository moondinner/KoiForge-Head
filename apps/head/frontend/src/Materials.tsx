import {useEffect,useRef,useState,type ReactNode} from 'react'
import {ArrowUpRight, Check, CircleAlert, File, Images, Layers3, X, ZoomIn} from 'lucide-react'
import type {Asset, Part, Version, Inspect, Edit} from './api'

const adopted = (part?:Part)=>part?.versions.find(v=>v.version===part.adopted)
export const preferred = (part?:Part)=>part?.adopted ? adopted(part) :
  part?.versions.find(v=>v.eligible) ?? part?.versions[0]
const size = (n:number)=>n<1024?n+' B':n<1048576?Math.round(n/1024)+' KiB':(n/1048576).toFixed(1)+' MiB'
export function preview(file:Asset) {
  return file.preview && (file.preview.startsWith('/api/role-studio/image?')?file.preview+'&thumb=1':file.preview)
}
export function Picture({src,alt}:{src?:string|null,alt:string}) {
  const [failed,setFailed] = useState('')
  if(!src || failed===src) return <span className="rs-fallback"><Images/>{src?'预览不可用':alt}</span>
  return <img src={src} alt={alt} loading="lazy" onError={()=>setFailed(src)}/>
}
function Tag({children,ok=false}:{children:ReactNode,ok?:boolean}) {
  return <span className={'rs-tag'+(ok?' is-ready':'')}>{ok && <Check/>}{children}</span>
}
export function Notice({children}:{children:ReactNode}) {
  return <div className="rs-note"><CircleAlert/><span>{children}</span></div>
}
function External({url,children,primary=false}:{url:string,children:ReactNode,primary?:boolean}) {
  return <a href={url} className={primary?'rs-action':'rs-link'} target="_blank" rel="noreferrer">{children}<ArrowUpRight/></a>
}

export function Lightbox({file,close}:{file:Asset,close:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [zoom,setZoom] = useState(false)
  useEffect(()=>{dialog.current?.showModal()},[])
  return <dialog ref={dialog} aria-label={file.label} onClose={close} className="rs-modal"
    onClick={e=>{if(e.target===dialog.current)dialog.current.close()}}>
    <div className="rs-row"><h2>{file.label}</h2>
      {file.preview&&<button onClick={()=>setZoom(!zoom)}><ZoomIn/>{zoom?'适应窗口':'原始尺寸'}</button>}
      <button aria-label="关闭预览" onClick={()=>dialog.current?.close()}><X/></button>
    </div>
    {file.preview&&<div className={'rs-original'+(zoom?' is-zoomed':'')}><Picture src={file.preview} alt={file.label}/></div>}
    <p>{file.path||file.source} · {size(file.bytes)}</p><small>SHA-256　{file.hash}</small>
  </dialog>
}

function Files({files,inspect}:{files:Asset[],inspect:Inspect}) {
  return <div className="rs-files">{files.map((file,i)=>
    <button className="rs-file" key={file.hash+i} onClick={()=>inspect(file)}>
      <span className="rs-media">{file.preview?<Picture src={preview(file)} alt={file.label}/>:<File/>}</span>
      <span>{file.label}</span><small>{file.source||size(file.bytes)}</small>
    </button>)}</div>
}

function VersionFiles({version,inspect}:{version:Version,inspect:Inspect}) {
  return <section className="rs-panel">
    <div className="rs-row"><h2>{version.version}</h2><Tag ok={version.eligible}>{version.status}</Tag></div>
    {version.uses.length>0&&<small>依赖　{version.uses.join('、')}</small>}
    {version.reason&&<Notice>{version.reason}</Notice>}
    <Files files={version.files} inspect={inspect}/>
    <details><summary>来源与引用</summary>
      <p>上游　{version.uses.join('、')||'无'}</p>
      <p>使用位置　{version.usedBy.join('、')||'暂无引用'}</p>
      {version.notes.map((n,i)=><p key={i}>{n}</p>)}
    </details>
  </section>
}

type MaterialPanel = (code:string, view:(version:string)=>void)=>ReactNode

export function Inspector({part,edit,inspect,panel}:{part:Part,edit:Edit,inspect:Inspect,panel:MaterialPanel}) {
  const current = adopted(part)
  const [number,select] = useState(preferred(part)?.version || part.versions[0]?.version)
  const [compare,pin] = useState('')
  const viewing = part.versions.find(v=>v.version===number)
  const other = current ?? part.versions.find(v=>v.version===compare)
  const firstPortrait = part.code==='00' && !part.adopted && part.versions.length===1 && viewing?.eligible
  function showVersion(version:Version,status=version.status){
    // Older shared versions can also hold a body reference for Studio.
    const files=part.code==='00'?version.files.filter(f=>f.slot==='face'):version.files
    return <VersionFiles version={{...version,status,files}} inspect={inspect}/>
  }
  return <>
    <div className="rs-row"><h2>{part.name}</h2>
      {part.adopted&&<Tag ok={!!current?.eligible}>当前采用 {part.adopted}</Tag>}
      {firstPortrait&&<><span>正面头像已保存，核对后即可采用。</span>
        <button className="rs-action" onClick={()=>edit('select',{part:part.name,version:viewing.version})}>采用 {viewing.version}</button></>}
      {part.url&&<External url={part.url}>{part.action}</External>}
    </div>
    {panel(part.code,select)}
    <div className="rs-versions">
      {part.adopted&&!current&&<Notice>{part.hint}</Notice>}
      {!!part.versions.length&&<div className="rs-controls">
        {part.versions.map(v=><button key={v.version} aria-pressed={v===viewing}
          onClick={()=>select(v.version)}>{v===current&&<Check/>}{v.version}</button>)}
        {!current && part.versions.length>1 && viewing && <button className="rs-secondary"
          onClick={()=>pin(compare?'':viewing.version)}><Layers3/>{compare?'取消对比 '+compare:'固定此版对比'}</button>}
        {!firstPortrait && viewing && viewing!==current && viewing.eligible &&
          <button className="rs-action" onClick={()=>edit('select',{part:part.name,version:viewing.version})}>采用 {viewing.version}</button>}
        {part.adopted && viewing===current && <button onClick={()=>edit('select',{part:part.name,version:''})}>取消采用</button>}
      </div>}
      {compare===number&&!current&&<small>已固定 {number}，点另一个版本并排查看。</small>}
      {viewing && <div className={other&&other!==viewing?'rs-compare':'rs-single'}>
        {other&&other!==viewing&&showVersion(other,current?'当前采用':'对比基准')}
        {showVersion(viewing,viewing===current&&viewing.eligible?'当前采用':viewing.status)}
      </div>}
      <small>下游模块　{part.usedBy.join('、')||'无'}</small>
    </div>
  </>
}

