// Local UI regression. Requires 塔菲. Intercept every write before it leaves the browser.
import {chromium} from 'playwright'
import assert from 'node:assert/strict'
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
try{
const page=await browser.newPage({serviceWorkers:'block'})
const origin='http://127.0.0.1:8767'
let pins,starts=[],dialogs=[]
page.on('dialog',async d=>{dialogs.push(d.message());await d.accept()})
await page.route('**/*',async route=>{
 const req=route.request(),url=new URL(req.url()),p=url.pathname
 if(url.origin!==origin)return route.abort()
 const reply=json=>route.fulfill({json})
 if(req.method()==='GET'){
  if(p==='/api/character-pilot'){
   pins=await (await route.fetch()).json()
   pins.modules[0].adopted=null
   const raw=pins.modules[0].versions[0]
   pins.modules[0].versions=[{...raw,version:'h001',eligible:true,files:raw.files.filter(f=>f.slot==='face')}]
   pins.modules[1].adopted=pins.modules[2].adopted=null
   return reply(pins)
  }
  if(p==='/api/role-studio/head')return reply({ready:!!pins?.modules[1].adopted,full:!!pins?.modules[2].adopted,token:'head',task:null,results:[],warnings:[]})
  if(p==='/api/material-studio/status')return reply({task:{id:'test',state:'done',message:'OK',version:'h002'}})
  return route.continue()
 }
 let b=req.postDataJSON();starts.push([p,b.part,b.confirmed])
 if(p==='/api/material-studio/plan')return reply({paid:3,token:'token'})
 if(p==='/api/material-studio/start')return reply({state:'running',id:'test',message:'测试'})
 if(p==='/api/character-pilot/select'){
  pins.modules.find(m=>m.name===b.part).adopted=b.version;pins.revision+='a'
  return reply(pins)
 }
 if(p==='/api/role-studio/head/start')return reply({state:'done'})
 return route.abort()
})
await page.goto(origin)
const btn=name=>page.getByRole('button',{name,exact:true})
await btn('打开塔菲').click()
await btn('制作完整头部').click({timeout:10000})
for(let i=0;i<100&&starts.at(-1)?.[0]!=='/api/role-studio/head/start';i++)await page.waitForTimeout(100)
assert.match(dialogs[0],/首版正面头像 h001/)
assert.match(dialogs[0],/最多 10 次/)
assert.deepEqual(starts.filter(x=>x[0].endsWith('/select')).map(x=>x[1]),['原图','光头分区','五官'])
assert.equal(dialogs.length,1)
assert.equal(starts.at(-1)[0],'/api/role-studio/head/start')
assert.deepEqual(starts.filter(x=>x[0].endsWith('studio/start')).map(x=>x[2]),[3,3])
}finally{await browser.close()}
})()
