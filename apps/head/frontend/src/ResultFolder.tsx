import {useState, type ReactNode} from 'react'
import {FolderOpen} from 'lucide-react'

type Props={
  file:string, label:string, open:()=>Promise<unknown>, disabled?:boolean, children?:ReactNode
}

export default function ResultFolder({file,label,open,disabled,children}:Props){
  const [busy,wait]=useState('')
  const [note,notify]=useState('')
  const [error,warn]=useState('')
  const folder=file.replace(/[\\/][^\\/]+$/,'')
  const name=file.slice(folder.length+1)
  async function act(action:'open'|'copy'){
    wait(action);notify('');warn('')
    try{
      if(action==='copy'){
        await navigator.clipboard.writeText(folder)
        notify('已复制目录路径，可粘贴到资源管理器地址栏。')
      }else{
        const response=await open() as {state?:string}
        notify(response.state==='foreground'?'已定位到 '+name:
          response.state==='background'?'目录已打开。若窗口被遮挡，可按 Alt + Tab 切换到资源管理器。':
          '已请求打开，暂未确认窗口。可复制下方路径到资源管理器。')
      }
    }catch(e){
      warn(action==='copy'?'复制失败，请手动复制下方路径。':e instanceof Error?e.message:'打开失败，请复制下方路径。')
    }finally{wait('')}
  }
  return <>
    <div className="rs-controls">
      <button className="rs-secondary" disabled={disabled||!!busy} onClick={()=>act('open')}><FolderOpen/>
        {busy==='open'?'正在定位文件…':label}</button>
      <button className="rs-link" disabled={!!busy} onClick={()=>act('copy')}>复制目录路径</button>
      {children}
    </div>
    {note&&<small role="status">{note}</small>}
    {error&&<p role="alert">{error}</p>}
    {(note||error||busy)&&<small className="rs-folder-path">{folder}</small>}
  </>
}
