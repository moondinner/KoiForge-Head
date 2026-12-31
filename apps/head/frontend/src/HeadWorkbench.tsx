import type {ComponentProps,ReactNode} from 'react'
import {ArrowLeft,ImagePlus} from 'lucide-react'
import HeadStudio from './HeadStudio'

type Props=ComponentProps<typeof HeadStudio> & {
  busy:boolean, lookControl:ReactNode, portrait:ReactNode, notices:ReactNode,
  input?:string, children:ReactNode
}

export default function HeadWorkbench({busy,lookControl,portrait,notices,input,children,...studio}:Props){
  const {pilot,choose}=studio
  return <main className="hw-page" aria-busy={busy} inert={busy}>
    <div className="rs-heading">
      <h1>{pilot.role}</h1>
      {lookControl}
      <small className="hw-share">单头像版本独立选用。头壳结果仅在交接后共享。</small>
    </div>
    {notices}
    {input?<section className="hw-material" data-part={input}>
      <nav className="rs-controls" aria-label="头壳素材">
        <button className="rs-secondary" onClick={()=>choose('')}><ArrowLeft/>返回头壳制作</button>
        {pilot.modules.slice(0,3).map(m=><button key={m.code} aria-pressed={m.code===input}
          onClick={()=>choose(m.code)}>{m.name}</button>)}
      </nav>
      {children}
    </section>:<div className="hw-layout">
      <aside className="hw-reference">
        <div className="rs-row"><h2>头像参考图</h2>
          <small>{pilot.modules[0]?.adopted||(portrait?'候选原图':'待补充')}</small>
        </div>
        {portrait||<button className="hw-add" onClick={()=>choose('00')}><ImagePlus/>补充原图</button>}
      </aside>
      <HeadStudio key={pilot.revision} {...studio}/>
    </div>}
  </main>
}
