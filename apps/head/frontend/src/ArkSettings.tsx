import {createContext, useCallback, useContext, useEffect, useRef, useState} from 'react'
import type {ReactNode} from 'react'
import {Check, KeyRound, LockKeyhole, X} from 'lucide-react'
import type {Api} from './api'

type Settings={configured:boolean,model:string,endpoint:string}
type Action='read'|'check'|'save'|'clear'
type Controls={open:()=>void,read:()=>void,configured?:boolean,failed:boolean}
const ArkContext=createContext<Controls|null>(null)
const base='role-studio/ark'

export function ArkButton(){
  const ark=useContext(ArkContext)
  return ark&&<button className="ark-launch" onClick={ark.open} aria-haspopup="dialog">
    <KeyRound/>方舟设置
  </button>
}

export function ArkNotice(){
  const ark=useContext(ArkContext)
  const read=ark?.read
  useEffect(()=>{read?.()},[read])
  if(!ark||ark.configured||(!ark.failed&&ark.configured===undefined))return null
  return <div className="ark-notice">
    <KeyRound/>
    <span>{ark.failed?'无法读取方舟配置。':'尚未配置方舟密钥。'}可继续复用缓存，生成新图前请先配置。</span>
    <button className="rs-secondary" onClick={ark.open} aria-haspopup="dialog">配置方舟</button>
  </div>
}

export function ArkProvider({api,enabled,children}:{api:Api,enabled:boolean,children:ReactNode}){
  const dialog=useRef<HTMLDialogElement>(null)
  const input=useRef<HTMLInputElement>(null)
  const [shown,show]=useState(false)
  const [settings,setSettings]=useState<Settings>()
  const [message,report]=useState('')
  const [error,warn]=useState('')
  const [pending,wait]=useState<Action>()
  const working=useRef(false)

  // No credentials in React state, storage, navigation, task options or error messages.
  const perform=useCallback(async(action:Action)=>{
    if(!enabled||working.current)return
    if(action==='clear'&&!window.confirm('清除头壳工作台保存的方舟密钥？清除后，本工作台的所有角色都将暂停方舟出图，直到再次配置。'))return
    warn('')
    report('')
    if(action==='save'){
      const key=input.current?.value.trim()||''
      if(!/^[!-~]{8,1024}$/.test(key)||!/[a-z0-9]/i.test(key)||key.includes('*')||key.includes('://')||/^Bearer/i.test(key)){
        warn('请输入完整的方舟 API Key，去掉空格、掩码和 Bearer 前缀。')
        input.current?.focus()
        return
      }
    }
    working.current=true
    wait(action)
    try{
      const result:Settings=action==='save'?await api(base+'/save',{key:input.current!.value.trim()}):
        action==='clear'?await api(base+'/clear',{}):await api(base)
      if(typeof result?.configured!=='boolean'||!result.endpoint||!result.model)throw Error()
      const {configured,model,endpoint}=result
      setSettings({configured,model,endpoint})
      if(action==='check')report(configured?'本机已保存方舟密钥。':'本机尚未保存方舟密钥。')
      if(action==='save')report('方舟密钥已保存。')
      if(action==='clear')report('方舟密钥已清除。')
    }catch{
      setSettings(undefined)
      warn(action==='save'||action==='clear'?'无法确认更改，请重新检查本机配置。':'无法读取 Windows 凭据，请检查本机服务后重试。')
    }finally{
      if(input.current&&(action==='save'||action==='clear'))input.current.value=''
      working.current=false
      wait(undefined)
    }
  },[api,enabled])
  const read=useCallback(()=>{void perform('read')},[perform])
  useEffect(()=>{
    if(!enabled){show(false);return}
    if(shown){
      dialog.current?.showModal()
      input.current?.focus()
      read()
    }
  },[enabled,shown,read])
  const writing=pending==='save'||pending==='clear'
  const ready=settings?.configured
  return <ArkContext.Provider value={enabled?{open:()=>show(true),read,configured:ready,failed:!settings&&!!error}:null}>
    {children}
    {enabled&&shown&&<dialog ref={dialog} className="ark-settings" aria-label="方舟设置"
      onCancel={event=>{if(writing)event.preventDefault()}}
      onClose={()=>{if(input.current)input.current.value='';show(false)}}>
      <div className="ark-title">
        <h2>方舟设置</h2>
        <span className={'rs-tag'+(ready?' is-ready':'')}>{ready&&<Check/>}
          {pending==='read'?'读取中…':ready?'已配置':settings?'未配置':'状态未知'}
        </span>
        <button aria-label="关闭方舟设置" disabled={writing} onClick={()=>dialog.current?.close()}><X/></button>
      </div>
      <p>光头分区和五官补图直连火山方舟。头壳工作台的密钥独立保存。</p>
      <dl>
        <dt>服务地址</dt><dd>{settings?.endpoint||'—'}</dd>
        <dt>图像模型</dt><dd>{settings?.model||'—'}</dd>
      </dl>
      <label>方舟 API Key
        <input ref={input} type="password" aria-label="方舟 API Key" autoComplete="off"
          spellCheck={false} autoCapitalize="off" autoCorrect="off" data-1p-ignore data-lpignore="true"
          placeholder={ready?'已保存，输入新密钥可替换':'粘贴方舟 API Key'} disabled={writing}
          onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing&&settings)void perform('save')}}/>
      </label>
      <small className="ark-privacy"><LockKeyhole/>密钥保存在当前用户的 Windows 凭据管理器中，所有角色共用。</small>
      <div className="ark-actions">
        <button className="rs-secondary" disabled={!!pending} onClick={()=>perform('check')}>
          {pending==='check'?'检查中…':'检查配置'}
        </button>
        {ready&&<button className="ark-clear" disabled={!!pending} onClick={()=>perform('clear')}>清除密钥</button>}
        <button className="rs-action" disabled={!settings||!!pending} onClick={()=>perform('save')}>
          {pending==='save'?'保存中…':ready?'替换密钥':'保存密钥'}
        </button>
      </div>
      <small>检查配置仅核对本机已保存的密钥，不联网、不验证权限或余额。</small>
      {error?<p role="alert">{error}</p>:message?<p role="status">{message}</p>:null}
    </dialog>}
  </ArkContext.Provider>
}
