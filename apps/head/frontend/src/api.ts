export const PORTRAIT_LABEL='正面头像'
export type Api = (path:string, data?:object)=>Promise<any>
export type Asset = {label:string, bytes:number, hash:string, preview:string|null, source?:string, path?:string, slot?:string}
type Entry = Asset & {path:string, kind:'original'|'material'}
export type Role = {id:string, name:string, pilot:boolean, materials:Entry[], cover:string|null, issues:string[]}
export type Catalog = {roles:Role[], issues:string[]}
export type Version = {
  version:string, status:string, eligible:boolean, reason:string, files:Asset[],
  uses:string[], usedBy:string[], notes:string[]
}
export type Part = {
  code:string, name:string, adopted:string|null, status:string, hint:string, url:string|null,
  action:string, versions:Version[], uses:string[], usedBy:string[]
}
export type Pilot = {
  correction?:{look:string,note:string}|null,
  id:string, role:string, look:string, looks:string[], revision:string, issues:string[], modules:Part[],
  releases:{id:string, created:string, parts:Record<string,string>}[]
}

export type Library = {edition:string, configured:boolean, release?:string, home?:string}
export type Inspect = (file:Asset)=>void
export type Edit = (action:'select'|'look', params?:Record<string,string>)=>Promise<void>
export type Route = {role:string, look:string, part:string}
export function message(error:unknown){
  return error instanceof Error && !(error instanceof TypeError)?error.message:'无法连接头壳工作台，请检查本机服务。'
}

export const api:Api=async(path,data)=>{
  const response=await fetch('/api/'+path,data?{
    method:'POST',headers:{'Content-Type':'application/json','X-KoiForge':'lab'},body:JSON.stringify(data)
  }:{})
  if(!response.ok){
    const {detail}=await response.json().catch(()=>({}))
    throw Error(typeof detail==='string'&&detail!=='Not Found'?detail:'请求失败，请检查头壳工作台服务后重试。')
  }
  return response.json()
}
