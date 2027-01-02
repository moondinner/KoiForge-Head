import {useEffect, useRef, useState} from 'react'
import type {FormEvent} from 'react'
import {ArrowRight, ScanFace, Upload, X} from 'lucide-react'
import {PORTRAIT_LABEL as label} from './api'

type Props = {names:string[],close:()=>void,created:(id:string,portrait:boolean)=>void}

function Portrait({file,disabled,change,issue,warn}:{
  file?:File,disabled:boolean,change:(file?:File)=>void,issue?:string,warn:(s:string)=>void
}){
  const input=useRef<HTMLInputElement>(null)
  const [preview,show]=useState('')
  const [drag,highlight]=useState(false)
  useEffect(()=>{
    if(!file){show('');return}
    const url=URL.createObjectURL(file)
    show(url)
    return ()=>URL.revokeObjectURL(url)
  },[file])
  function pick(list:FileList|null){
    if(disabled||!list?.length)return
    const image=list[0]
    if(list.length!==1||!image.size||image.size>16*1024*1024||!/\.(png|jpe?g|webp)$/i.test(image.name)){
      warn('请选一张 16 MiB 以内的 PNG、JPEG 或 WebP 图片。')
      return
    }
    warn('')
    change(image)
  }
  return <div className="rs-new-ref" onDragOver={e=>{e.preventDefault();if(!disabled)highlight(true)}}
    onDragLeave={e=>{if(!(e.relatedTarget instanceof Node)||!e.currentTarget.contains(e.relatedTarget))highlight(false)}}
    onDrop={e=>{e.preventDefault();highlight(false);pick(e.dataTransfer.files)}}>
    <input hidden type="file" aria-label={'上传'+label} ref={input} disabled={disabled}
      accept="image/png,image/jpeg,image/webp" onChange={e=>{pick(e.target.files);e.target.value=''}}/>
    <button type="button" aria-label={(file?'替换':'选择')+label} className="rs-new-drop" data-drag={drag}
      disabled={disabled} onClick={()=>input.current?.click()}>
      {file&&preview?<><img src={preview} alt={label} onError={()=>warn('无法读取图片，请重新选择。')}/>
        <span className="rs-new-replace"><Upload/>替换</span></>:
        <><ScanFace/><strong>点击选择或拖入正面头像</strong><small>面部清晰，五官完整</small></>}
    </button>
    {(file||issue)&&<div className="rs-new-file"><small title={file?.name}>{file?.name||label}</small>
      <button type="button" aria-label={'移除'+label} disabled={disabled} onClick={()=>{change();warn('')}}><X/></button>
    </div>}
    {issue&&<p role="alert">{issue}</p>}
  </div>
}

export default function NewRole({names,close,created}:Props){
  const dialog=useRef<HTMLDialogElement>(null)
  const input=useRef<HTMLInputElement>(null)
  const [name,rename]=useState('')
  const [file,setFile]=useState<File>()
  const [issue,setIssue]=useState('')
  const [error,warn]=useState('')
  const [pending,wait]=useState(false)
  const sending=useRef(false)
  useEffect(()=>{dialog.current?.showModal();input.current?.focus()},[])
  function dismiss(){if(!sending.current)dialog.current?.close()}
  async function submit(e:FormEvent){
    e.preventDefault()
    if(sending.current||issue)return
    const title=name.trim().normalize()
    if(!/^[\p{L}\p{N}_（）() -]{1,48}$/u.test(title)){
      warn('请输入 1 至 48 个字符，可用文字、数字、空格、括号、下划线和短横线。')
      input.current?.focus()
      return
    }
    if(names.some(n=>n.normalize().toLowerCase()===title.toLowerCase())){
      warn('角色名已存在，请换一个名称或打开已有角色。')
      input.current?.select()
      return
    }
    sending.current=true
    wait(true)
    warn('')
    try{
      const query=new URLSearchParams({name:title,faceBytes:String(file?.size||0)})
      const body=new Blob(file?[file]:[],{type:'application/octet-stream'})
      const response=await fetch('/api/role-studio/create?'+query,{
        method:'POST',headers:{'X-KoiForge':'lab'},body
      })
      const result=await response.json().catch(()=>null)
      if(!response.ok||!result?.id){
        throw Error(typeof result?.detail==='string'?result.detail:'创建失败，请检查图片和角色名。')
      }
      created(result.id,!!file)
    }catch(err){
      warn(err instanceof Error&&!(err instanceof TypeError)?err.message:'连接中断，请刷新角色库确认是否已创建。')
      sending.current=false
      wait(false)
    }
  }
  return <dialog className="rs-new" ref={dialog} aria-labelledby="rs-new-title" onClose={close}
    onCancel={e=>{if(sending.current)e.preventDefault()}}>
    <form onSubmit={submit}>
      <div className="rs-new-title"><h2 id="rs-new-title">新建角色</h2>
        <button type="button" aria-label="关闭" disabled={pending} onClick={dismiss}><X/></button></div>
      <label className="rs-new-name">角色名称
        <input ref={input} value={name} placeholder="输入角色名称" maxLength={48} disabled={pending}
          autoComplete="off" onChange={e=>{rename(e.target.value);warn('')}}/>
      </label>
      <div>
        <div className="rs-new-caption"><strong>正面头像</strong><small>选填，可稍后上传</small></div>
        <Portrait file={file} disabled={pending} issue={issue} warn={setIssue}
          change={next=>{setFile(next);warn('')}}/>
        <small>支持 PNG、JPEG 和 WebP，图片不超过 16 MiB，短边至少 320 像素。</small>
      </div>
      <p className="rs-new-next">{file?'头像将保存为首版原图，创建后可直接点击「制作完整头部」。':
        '创建后可在默认造型的「原图」页上传头像。'}</p>
      {error&&<p role="alert">{error}</p>}
      <div className="rs-new-actions">
        <button type="button" disabled={pending} onClick={dismiss}>取消</button>
        <button type="submit" className="rs-action" disabled={pending||!!issue}>{pending?'正在创建…':'创建角色'}<ArrowRight/></button>
      </div>
    </form>
  </dialog>
}
