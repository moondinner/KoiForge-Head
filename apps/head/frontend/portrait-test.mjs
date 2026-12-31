// Offline Head UI checks. All requests, including uploads and paid plans, are intercepted.
import assert from 'node:assert/strict'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {chromium} from 'playwright'

const origin='http://127.0.0.1:8767',screens=process.argv[2]
const browser=await chromium.launch({channel:'chrome'})
try{
  const page=await browser.newPage({viewport:{width:1280,height:860},serviceWorkers:'block'})
  page.setDefaultTimeout(6500)
  const bytes=Buffer.from(await page.evaluate(()=>{
    const canvas=document.createElement('canvas')
    canvas.width=canvas.height=360
    const ctx=canvas.getContext('2d')
    ctx.fillStyle='#badfd8'
    ctx.fillRect(0,0,360,360)
    return canvas.toDataURL().split(',')[1]
  }),'base64')
  const face={name:'face.png',mimeType:'image/png',buffer:bytes}
  const label='正面头像',look='默认造型'
  const history={id:'a'.repeat(32),name:'旧角色',pilot:true,cover:null,materials:[],issues:[]}
  const roles=[history],requests=[],errors=[]
  const portrait={slot:'face',label,bytes:bytes.length,hash:'face',preview:'/portrait.png'}
  const body={slot:'body',label:'全身 T-Pose',bytes:1,hash:'body',preview:'/forbidden.png'}
  const version=(version,files=[portrait])=>({version,files,status:'可采用',eligible:true,uses:[],usedBy:[],notes:[]})
  let current,adopted,versions,revision
  const context=()=>({id:current.id,look,revision})
  const pilot=()=>({...context(),role:current.name,looks:[look],issues:[],releases:[],
    modules:['原图','光头分区','五官'].map((name,i)=>({name,code:'0'+i,uses:[],usedBy:[],
      adopted:i===0?adopted:null,versions:i===0?versions:[]}))})
  const slot=(label,preview=null)=>({label,preview,source:preview?'已有素材':'待补'})
  const button=name=>page.getByRole('button',{name,exact:true})
  const shot=name=>screens&&page.screenshot({path:join(screens,name+'.png'),fullPage:true})
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/*',async route=>{
    const req=route.request()
    const url=new URL(req.url()),path=url.pathname,q=url.searchParams
    assert.equal(url.origin,origin)
    if(path==='/'||/^\/assets\/[\w.-]+$/.test(path)){
      const file=path==='/'?'/index.html':path
      return route.fulfill({path:fileURLToPath(new URL('./dist'+file,import.meta.url))})
    }
    const json=data=>route.fulfill({json:data})
    if(req.method()==='POST'){
      assert.equal(req.headers()['x-koiforge'],'lab')
      requests.push(path)
    }
    if(path==='/portrait.png')return route.fulfill({contentType:'image/png',body:bytes})
    if(path==='/api/library')return json({edition:'head',configured:true})
    if(path==='/api/role-studio')return json({roles,issues:[]})
    if(path==='/api/role-studio/ark')return json({configured:true,model:'mock',endpoint:'mock'})
    if(path==='/api/role-studio/create'){
      const name=q.get('name'),withPhoto=name==='头像角色'
      assert.deepEqual(Object.fromEntries(q),{name,faceBytes:String(withPhoto?bytes.length:0)})
      assert.equal(req.headers()['content-type'],'application/octet-stream')
      assert.deepEqual(req.postDataBuffer()??Buffer.alloc(0),withPhoto?bytes:Buffer.alloc(0))
      current={...history,name,id:String(roles.length).repeat(32)}
      roles.push(current)
      versions=withPhoto?[version('h001')]:[]
      revision='initial'
      adopted=null
      return json({id:current.id})
    }
    if(path==='/api/character-pilot'){
      if(q.get('id')===history.id){
        current=history
        versions=[version('v001',[body,portrait]),version('h002')]
        adopted='v001'
        revision='old'
      }
      assert.equal(q.get('id'),current.id)
      return json(pilot())
    }
    if(path==='/api/character-pilot/select'){
      assert.deepEqual(req.postDataJSON(),{...context(),part:'原图',version:'h001'})
      adopted='h001'
      revision='adopted'
      return json(pilot())
    }
    if(path==='/api/role-studio/head')return json({ready:false,results:[],warnings:[],task:null})
    if(path==='/api/material-studio'){
      const original=q.get('part')==='00'
      const slots=original?[slot(label,versions.length?portrait.preview:null)]:[slot('成品光头'),slot('五官分区')]
      if(current===history&&original)slots.push(slot(body.label,body.preview))
      return json({slots,canPay:!original,task:null})
    }
    if(path==='/api/material-studio/upload'){
      assert.equal(q.get('part'),'00')
      assert.equal(q.get('label'),label)
      assert.deepEqual(req.postDataBuffer(),bytes)
      return json({token:'upload',name:face.name,preview:portrait.preview})
    }
    if(path==='/api/material-studio/plan'||path==='/api/material-studio/start'){
      const payload=req.postDataJSON(),local=payload.part==='00',paid=local?0:2
      const expected={...context(),part:local?'00':'01',manual:false,uploads:local?{[label]:'upload'}:{},
        intent:local?'local':'generate'}
      if(path.endsWith('/plan')){
        assert.deepEqual(payload,expected)
        return json({paid,token:'quote',missing:local?[]:['成品光头','五官分区'],reused:[]})
      }
      assert.deepEqual(payload,{...expected,token:'quote',confirmed:paid})
      if(local)versions=[version('h001')]
      return json({id:'mock',state:'done',message:'模拟完成',version:'h001'})
    }
    errors.push(req.method()+' '+path)
    return route.abort()
  })
  const create=async name=>{
    await button('新建角色').click()
    await page.getByLabel('角色名称').fill(name)
    assert.equal(await page.locator('.rs-new input[type=file]').count(),1)
    assert.doesNotMatch(await page.getByRole('dialog').innerText(),/全身|T-Pose|两张|配对/)
  }
  const file=page.getByLabel('上传正面头像',{exact:true})
  await page.goto(origin)
  await create('头像角色')
  await shot('create')
  await file.setInputFiles({...face,name:'invalid.txt'})
  assert.ok(await button('创建角色').isDisabled())
  await file.setInputFiles(face)
  await page.getByText(/头像将保存为首版原图/).waitFor()
  await page.setViewportSize({width:320,height:680})
  assert.equal(await page.getByRole('dialog').evaluate(el=>el.scrollWidth<=el.clientWidth),true)
  await shot('selected-mobile')
  await button('创建角色').click()
  await button('采用 h001').waitFor()
  await file.waitFor({state:'attached'})
  assert.equal(await page.locator('.ms-slot').count(),1)
  assert.equal(new URL(page.url()).searchParams.get('part'),'00')
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),320)
  await page.setViewportSize({width:1280,height:860})
  await shot('candidate')
  page.once('dialog',async d=>{
    assert.match(d.message(),/采用 原图 h001.*仅更新头壳工作台/)
    await d.accept()
  })
  await button('采用 h001').click()
  await page.getByText('当前采用 h001').waitFor()
  await button('光头分区').click()
  await button('生成光头分区').click()
  const confirmation=page.getByRole('dialog',{name:'确认付费生成'})
  assert.match(await confirmation.innerText(),/最多 2 次/)
  assert.match(await confirmation.innerText(),/火山方舟/)
  await button('取消').click()
  assert.ok(!requests.includes('/api/material-studio/start'))
  await button('生成光头分区').click()
  await button('确认生成').click()
  await page.getByText('模拟完成').waitFor()
  await button('切换角色').click()
  await create('空角色')
  await file.setInputFiles(face)
  await button('移除正面头像').click()
  await button('创建角色').click()
  await page.getByText('请上传一张正面头像。').waitFor()
  assert.ok(await button('保存原图').isDisabled())
  assert.equal(await page.locator('.rs-file').count(),0)
  await file.setInputFiles(face)
  await page.getByText('已上传').waitFor()
  await button('保存原图').click()
  await button('采用 h001').waitFor()
  assert.equal(await confirmation.count(),0)
  await button('切换角色').click()
  await button('打开旧角色').click()
  await button('选择原图').click()
  await button('取消采用').waitFor()
  await file.waitFor({state:'attached'})
  page.once('dialog',async d=>{
    assert.match(d.message(),/取消采用原图.*同步更新总工作台/)
    await d.dismiss()
  })
  await button('取消采用').click()
  await button('h002').click()
  await page.locator('.rs-compare').waitFor()
  assert.equal(await page.locator('.rs-compare .rs-file').count(),2)
  assert.doesNotMatch(await page.locator('main').innerText(),/全身|T-Pose|配对/)
  await shot('comparison')
  portrait.preview=null
  await button('返回头壳制作').click()
  await page.reload()
  await button('补充原图').waitFor()
  assert.equal(await button('选择原图').locator('img').count(),0)
  assert.deepEqual(errors,[])
  assert.equal(requests.filter(p=>p.endsWith('/start')).length,2)
  console.log('Head portrait UI OK: optional upload, h001 selection, local save, Ark confirmation, v001 + h002 comparison. All requests mocked.')
}finally{await browser.close()}
