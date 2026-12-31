// No server needed. Intercept every request and exercise error recovery plus revision binding.
import assert from 'node:assert/strict'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {chromium} from 'playwright'

const screens=process.argv[2]
const origin='http://127.0.0.1:8767'
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,reducedMotion:'reduce'})
  page.setDefaultTimeout(7000)
  const errors=[]
  const name='晴天'.repeat(24),id='a'.repeat(32),look='修正造型'.repeat(9)
  const role={id,name,pilot:true,cover:null,materials:[],issues:[]}
  const catalog={roles:[role],issues:[]}
  const modules=['原图','光头分区','五官'].map((name,i)=>({
    name,code:'0'+i,versions:[{version:'v001',status:'可采用',eligible:true,uses:[],usedBy:[],files:[],notes:[]}],
    uses:[],usedBy:[],adopted:i===2?null:'v001'
  }))
  let ready,release,retry=0,version='before',running=false,cancelled=false
  const hold=new Promise(resolve=>{release=resolve})
  const pending=new Promise(resolve=>{ready=resolve})
  const headers=()=>({id,look,revision:version})
  const pilot=()=>({...headers(),role:name,looks:[look],issues:[],modules,releases:[]})
  const task={state:'running',task:'task001',mode:'fit',label:'正在拟合'}
  const latest=()=>running?task:cancelled?{...task,state:'cancelled',label:'已停止'}:null
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url())
    const {pathname:path,searchParams:q}=url
    assert.equal(url.origin,origin)
    if(path==='/'||/^\/assets\/[\w.-]+$/.test(path)){
      const file=path==='/'?'/index.html':path
      return route.fulfill({path:fileURLToPath(new URL('./dist'+file,import.meta.url))})
    }
    const json=(data,status=200)=>route.fulfill({json:data,status})
    if(path==='/api/library'){
      if(retry===0){retry++;ready();await hold;return json({detail:'模拟服务异常'},503)}
      return json({edition:retry++===1?'studio':'head',configured:true})
    }
    if(path==='/api/role-studio')return json(catalog)
    if(path==='/api/character-pilot')return json(pilot())
    if(path==='/api/role-studio/head'){
      assert.equal(q.get('revision'),version)
      return json({ready:true,full:!!modules[2].adopted,token:'test',route:'K0',warnings:[],results:[],task:latest()})
    }
    if(path==='/api/role-studio/head/start'){
      assert.deepEqual(req.postDataJSON(),{...headers(),mode:'fit',token:'test'})
      running=true
      return json(task)
    }
    if(path==='/api/role-studio/head/task')return json(latest())
    if(path==='/api/role-studio/head/cancel'){
      assert.deepEqual(req.postDataJSON(),headers())
      assert.equal(q.get('task'),task.task)
      running=false
      cancelled=true
      return json({})
    }
    if(path==='/api/material-studio')return json({slots:[],canPay:false,task:null})
    if(path==='/api/character-pilot/select'){
      assert.deepEqual(req.postDataJSON(),{...headers(),part:'五官',version:'v001'})
      modules[2].adopted='v001'
      version='after'
      return json(pilot())
    }
    errors.push(req.method()+' '+path)
    return route.abort()
  })
  const button=name=>page.getByRole('button',{name,exact:true})
  const shot=label=>screens&&page.screenshot({path:join(screens,label+'.png'),fullPage:true})
  await page.goto(origin)
  await pending
  await page.getByText('正在读取角色库…').waitFor()
  await shot('loading')
  release()
  await page.getByText('模拟服务异常').waitFor()
  await shot('error')
  await button('重试').tap()
  await page.getByRole('alert').filter({hasText:'独立头壳工作台'}).waitFor()
  await shot('permission')
  catalog.roles=[]
  await button('重试').tap()
  await page.getByText(/暂无可制作/).waitFor()
  await shot('empty')
  catalog.roles=[role]
  await button('刷新工作台').tap()
  await button('打开'+name).tap()
  await button('制作灰模').waitFor()
  assert.ok(await button('制作完整头部').isDisabled())
  assert.ok(await button('制作灰模').isEnabled())
  for(const [width,height] of [[320,680],[390,844],[1440,900]]){
    await page.setViewportSize({width,height})
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width)
    const make=button('制作灰模')
    const size=await make.boundingBox()
    assert.ok(size.width>=44&&size.height>=44)
    const contrast=await make.evaluate(el=>{
      const {color,backgroundColor}=getComputedStyle(el)
      const l=text=>text.match(/\d+/g).reduce((sum,n,i)=>{
        const v=n/255
        return sum+[0.2126,0.7152,0.0722][i]*(v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
      },.05)
      return l(color)/l(backgroundColor)
    })
    assert.ok(contrast>4.5)
    await shot('partial-'+width)
  }
  await button('选择五官').tap()
  page.once('dialog',d=>d.accept())
  await button('采用 v001').tap()
  await button('取消采用').waitFor()
  await button('返回头壳制作').tap()
  await button('制作完整头部').waitFor()
  assert.ok(await button('制作完整头部').isEnabled())
  page.once('dialog',d=>d.accept())
  await button('制作灰模').tap()
  await button('停止任务').waitFor()
  await shot('running')
  page.once('dialog',d=>d.accept())
  await button('停止任务').tap()
  await page.getByText(/已停止/).waitFor()
  assert.equal(running,false)
  assert.equal(version,'after')
  assert.deepEqual(errors,[])
  console.log('Head simulated states OK: retry, wrong edition, empty, long content, adopted version, start and cancel.')
}finally{await browser.close()}
