import {$, api, el, button, request, notify, icon, modal, download, kindIcon, project} from './ui.js'
import * as graph from './graph.js'

let app, panel, active, checking = false, last, timer, offset = 0
const dialog = $('modal'), details = $('details')
export function init(ctx) { app = ctx }
const inputURL = name => api + 'input?' + new URLSearchParams({name})
const asset = (view, run) => view.area === 'input' ? inputURL(view.name) :
  api + 'asset?' + new URLSearchParams({area:view.area,name:view.name,run})
const text = (cls, value) => el('p',cls,value)
function drawer(title, mode) {
  panel = mode
  $('inspector').hidden = false
  $('panelTitle').textContent = title
  details.replaceChildren()
}
export function close() {
  panel = null
  $('inspector').hidden = true
}
$('closePanel').onclick = close
async function show(view, run) {
  const url = asset(view,run)
  const body = modal(view.name?.split('/').pop() || '文本预览', 'preview')
  if (view.kind === 'image') {
    const img = el('img','large')
    img.src = url
    img.alt = view.name
    body.append(img)
  } else if (view.kind === 'model') {
    const viewer = await import('./viewer.js')
    if (!dialog.open || !dialog.classList.contains('preview')) return
    try { await viewer.showModel(body,url,dialog) }
    catch (error) { body.replaceChildren(text('warning','模型预览失败 · ' + error.message)) }
  } else body.append(el('pre','largeText',view.text))
  if (view.kind !== 'text') body.append(button('下载文件','Download',
    () => download(url,view.name.split('/').pop()),'fileDownload'))
}
function media(view, run) {
  if (view.kind === 'text') {
    const preview = el('button','textPreview',view.text)
    preview.onclick = () => show(view,run)
    return preview
  }
  if (view.kind === 'model') return button('查看 3D 模型','Box',() => show(view,run),'modelPreview')
  const thumb = el('button','thumbnail')
  const image = el('img')
  image.alt = view.name
  image.decoding = 'async'
  image.src = asset(view,run)
  thumb.append(image)
  thumb.onclick = () => show(view,run)
  return thumb
}
export function preview(n, views, slot) {
  const first = views.find(v=>v.kind !== 'text') || views[0]
  if (n.type === 'LoadImage' && n.data.image) {
    if (app.nodes.LoadImage.inputs.image.choices.includes(n.data.image)) {
      slot.append(media({kind:'image',name:n.data.image,area:'input'}))
    } else slot.append(text('warning','未找到项目图片，请重新选择'))
  } else if (first) slot.append(media(first,last?.id))
  else if (n.type.startsWith('Preview')) {
    const placeholder = el('div','slotEmpty')
    placeholder.append(icon(kindIcon(n.type)))
    slot.append(placeholder)
  }
}
const transferring = new Set()
export const uploading = () => transferring.size > 0
export function imageSlot(n, key) {
  const row = el('div','m0Slot')
  const name = n.data[key]
  const id = n.id + ':' + key
  const chooser = el('input')
  chooser.type = 'file'
  chooser.accept = 'image/png,image/jpeg,image/webp,image/bmp'
  chooser.hidden = true
  const pick = button((name ? '替换' : '上传') + key,'Upload',()=>chooser.click(),'m0Pick')
  const fallback = n.type === 'KFM0Pair' ?
    (n.data.character === '使用新角色双图' ? '必填' : '角色原图') : '自动'
  const status = el('small','',name || fallback)
  status.title = name || '点击上传或拖入单张图片'
  const transfer = async files => {
    if (!files.length || transferring.has(id)) return
    if (files.length !== 1 || !chooser.accept.split(',').includes(files[0].type)) {
      notify('每个位置请放入一张 PNG、JPEG、WebP 或 BMP 图片',true)
      return
    }
    transferring.add(id)
    status.textContent = '上传中…'
    try { await upload(n,files[0],key) }
    catch (error) { status.textContent = name || '重试'; notify(error.message,true) }
    finally { transferring.delete(id); chooser.value = '' }
  }
  chooser.onchange = () => transfer(chooser.files)
  row.ondragover = e => { e.preventDefault(); e.stopPropagation() }
  row.ondrop = e => { e.preventDefault(); e.stopPropagation(); transfer(e.dataTransfer.files) }
  row.append(chooser,pick,status)
  if (name) {
    row.prepend(media({area:'input',kind:'image',name}))
    row.append(button('清除' + key,'X',()=>{
      if (transferring.has(id)) return
      graph.change(()=>n.data[key]='')
      if (panel === 'node' && graph.one() === n) inspect(n)
    },'icon'))
  }
  return row
}
export async function upload(n, file, key='image') {
  if (!file) return
  const result = await request('upload',file,{name:file.name,profile:app.profile})
  const pin = app.nodes.LoadImage.inputs.image
  pin.choices = result.images
  pin.default ||= result.name
  if (!graph.current().nodes.includes(n)) return
  graph.change(() => n.data[key]=result.name)
  if (key === 'image' || (panel === 'node' && graph.one() === n)) inspect(n)
}
function field(n, k, pin, focus, linked) {
  const value = n.data[k] ?? pin.default
  const wrap = el('div','field')
  const line = el('div','paramLine')
  const label = el('label','',k)
  const id = 'param-' + details.childElementCount
  label.htmlFor = id
  line.append(label)
  if (n.type !== 'LoadImage' && !pin.choices) {
    const shown = n.pins?.includes(k) || linked
    const toggle = button(linked ? '断开参数连线' : shown ? '隐藏输入端口' : '显示输入端口','CircleDot',() => {
      graph.change(() => {
        if (linked) graph.current().links = graph.current().links.filter(l => l.to.node !== n.id || l.to.key !== k)
        n.pins = shown ? (n.pins||[]).filter(key=>key!==k) : [...(n.pins||[]),k]
      })
      inspect(n)
    },'icon')
    toggle.classList.toggle('on',!!shown)
    line.append(toggle)
  }
  wrap.append(line)
  let input
  if (pin.choices) {
    input = el('select')
    const options = pin.choices.includes(value) ? pin.choices : [value,...pin.choices]
    for (const v of options) input.add(new Option(String(v) || '请选择…', String(v)))
    input.value = String(value)
    input.classList.toggle('invalid',!pin.choices.includes(value))
  } else if (pin.type === 'BOOLEAN') {
    input = el('input')
    input.type='checkbox'
    input.checked = value
  } else if (pin.multiline) {
    input = el('textarea')
    input.rows = 6
    input.value = value
  } else {
    input = el('input')
    if (pin.type === 'INT' || pin.type === 'FLOAT') {
      input.type='number'
      input.step = pin.type === 'INT' ? '1' : 'any'
      if (pin.min !== undefined) input.min = pin.min
      if (pin.max !== undefined) input.max = pin.max
    }
    input.value = value
  }
  input.id = id
  input.disabled = linked
  input.placeholder = pin.placeholder || ''
  input.onchange = () => {
    let v = input.value
    if (pin.type === 'BOOLEAN') v = input.checked
    else if (pin.choices) v = pin.choices.find(x => String(x) === v) ?? v
    else if (input.type === 'number') {
      if (!input.validity.valid || input.value === '') {
        input.value = n.data[k] ?? pin.default
        notify('请输入有效数值 · ' + k,true)
        return
      }
      v = input.valueAsNumber
    }
    input.classList.remove('invalid')
    graph.change(() => n.data[k] = v, false)
    graph.redraw(n.id)
  }
  if (pin.type === 'BOOLEAN') line.prepend(input)
  else wrap.append(input)
  if (pin.tooltip || linked) wrap.append(text('hint',linked?'由上游节点提供':pin.tooltip))
  if (n.type === 'LoadImage') {
    const choose = el('input')
    choose.type = 'file'
    choose.accept = 'image/png,image/jpeg,image/webp,image/gif,image/bmp'
    choose.hidden = true
    choose.onchange = () => upload(n,choose.files[0])
    wrap.append(choose,button('上传到项目','Upload',() => choose.click(),'outline'))
  }
  details.append(wrap)
  if (focus) requestAnimationFrame(() => input.focus())
}
export function inspect(n, focus) {
  if (!n) { if (panel === 'node') close(); return }
  const spec = app.nodes[n.type]
  drawer('节点参数','node')
  details.append(el('h3','',n.title),el('code','',n.type))
  if (n.type === 'KFM0Pair') details.append(text('hint','上传优先。离线模式只复用已有图片并制作本地底稿。在线补齐缺图需选付费模式，填写 batch 批次名和 max_requests 请求上限。'))
  if (n.type === 'KFM0Head') details.append(text('hint','上传任一成品后保留原图，跳过 V2 融合。分区图须与光头图对齐。'))
  if (spec.description) details.append(text('hint',spec.description))

  for (const [k,p] of Object.entries(spec.inputs)) {
    const edge = graph.current().links.find(l => l.to.node === n.id && l.to.key === k)
    if (!edge && spec.package === 'koiforge_m0_upload' && p.placeholder === '上传原图') {
      details.append(imageSlot(n,k))
    } else if ('default' in p) field(n,k,p,focus===k,!!edge)
    else if (edge) {
      const src = graph.current().nodes.find(s=>s.id===edge.from.node)
      details.append(button(k + '  ·  ' + src.title,'MoveUpRight',()=>graph.focus(src.id),'sourceLink'))
    } else details.append(text(p.required?'warning':'hint',k + ' · ' + (p.required?'需要连线':'可选') + ' · ' + p.type))
  }
  if (n.type !== 'start' && n.type !== 'branch') {
    const btn = button('运行至此节点','Play',()=>run(n.id),'wide dark')
    btn.disabled = !!active
    details.append(btn)
  }
  const result = last?.name === app.file && last.events.find(e=>e.id===n.id && e.event==='finish')
  if (result) for (const view of result.views) details.append(media(view,last.id))
}
const caption = {done:'已完成', error:'运行失败', running:'运行中', cancelled:'已停止'}
function results() {
  drawer('运行记录','results')
  if (!last) { details.append(text('hint','运行工作流后，可以在这里查看各节点的耗时、预览和输出。')); return }
  details.append(el('h3','',last.name.replace(/\.json$/i,'')),el('code','',caption[last.state]))
  for (const event of last.events) {
    if (event.event === 'error') details.append(text('warning',event.message))
    if (event.event !== 'start') continue
    const item = el('div','runItem')
    const finished = last.events.find(e=>e.id===event.id && e.event==='finish')
    const title = button(event.title,finished?'CircleCheck':last.state==='running'?'LoaderCircle':'CircleAlert',
      ()=>{ if (app.file === last.name) graph.focus(event.id) },'jump')
    if (finished) title.append(el('small','',finished.blocked?'跳过':finished.ms+' ms'))
    item.append(title)
    if (finished) {
      for (const view of finished.views) item.append(media(view,last.id))
    }
    details.append(item)
  }
  details.append(button('查看运行日志','FileText',async()=>{
    const {tail} = await request('log',undefined,{run:last.id})
    modal('运行日志','preview').append(el('pre','largeText',tail || '没有额外日志'))
  },'wide outline'),button('打开输出目录','FolderOpen',()=>request('/api/'+project+'/output',{}),'wide outline'))
}
function showResults() {
  if (panel === 'results') close()
  else results()
}
$('toggleResults').onclick = $('progress').onclick = showResults
function display(evt) {
  if (!last || last.name !== app.file) return
  if (evt.event === 'start') graph.result(evt.id,{state:'running'},evt.link)
  if (evt.event === 'finish') graph.result(evt.id,{state:evt.blocked?'blocked':'done',views:evt.views})
  if (evt.event === 'error' || evt.event === 'cancelled') {
    const id = last.events.findLast(e=>e.event==='start')?.id
    if (id) graph.result(id,{state:evt.event})
  }
}
export function replay() {
  if (last && app.file === last.name) for (const evt of last.events) display(evt)
}
function update(snapshot) {
  last.state = snapshot.state
  last.events.push(...snapshot.events)
  offset += snapshot.events.length
  for (const evt of snapshot.events) display(evt)
  const total = last.events.find(e=>e.event==='plan')?.total
  const current = last.events.findLast(e=>e.event==='start')
  const done = last.events.filter(e=>e.event==='finish').length
  const status = $('progress')
  active = last.state === 'running'
  $('run').hidden = !!active
  $('stop').hidden = !active
  $('stop').disabled = false
  status.className = last.state
  status.textContent = active ? current ? current.title + '  ·  ' + done + '/' + total : '正在启动节点进程…' :
    caption[last.state] + '  ·  ' + done + ' 个节点'
  if (panel === 'results' && snapshot.events.length) {
    const scroll = details.scrollTop
    results()
    details.scrollTop = scroll
  }
  if (active) timer = setTimeout(poll, 330)
}
async function poll() {
  try {
    const snapshot = await request('status',undefined,{run:last.id,offset})
    update(snapshot)
    if (!active) {
      const error = last.events.find(e=>e.event==='error')
      if (error) notify(error.message,true,['查看记录',results])
      else if (last.state === 'done') notify('运行完成',false,['查看结果',results])
    }
  } catch (error) {
    notify(error.message,true,['重新连接',poll])
  }
}
export function resume(snapshot) {
  clearTimeout(timer)
  offset = 0
  last = snapshot && {...snapshot,events:[]}
  if (last) update(snapshot)
}
export async function run(target) {
  if (transferring.size) return notify('请等待素材上传完成再运行',true)
  if (active || checking || !graph.current()?.nodes.length) return
  const bp = graph.current()
  for (const n of bp.nodes) {
    const spec = app.nodes[n.type]
    if (spec.package !== 'koiforge_m0_upload') continue
    for (const [key,p] of Object.entries(spec.inputs)) {
      if (p.placeholder === '上传原图' && n.data[key] &&
          !app.nodes.LoadImage.inputs.image.choices.includes(n.data[key])) {
        return notify(n.title+' · '+key+' 已丢失，请重新上传或清除',true)
      }
    }
  }
  const paid = bp.nodes.some(n => Object.values(n.data).some(v => typeof v === 'string' &&
    /^(付费|调用 Seedream|联网生成)/.test(v)))
  const warning = paid ? '工作流选择了在线生成或付费模式，可能产生费用。确认运行？' : ''
  const draft = app.draft()
  if (app.pilot) {
    checking = true
    $('run').disabled = true
    try {
      const snapshot = JSON.stringify(bp)
      const {summary} = await request('/api/character-pilot/preflight',{...app.pilot,blueprint:bp})
      if (transferring.size || bp !== graph.current() || snapshot !== JSON.stringify(bp)) {
        return notify('预检期间工作流已修改，请重新运行以核对输入',true)
      }
      if (!confirm(summary+'\n\n'+(warning || '确认运行当前角色工作流？'))) return
    } catch(error) {
      return notify(error.message,true)
    } finally {
      checking = false
      $('run').disabled = !graph.current()?.nodes.length
    }
  } else if (paid && !confirm(warning)) return
  active = true
  $('run').disabled = true
  try {
    const {id} = await request('run',{...draft,target})
    graph.result(null)
    resume({id,name:app.file,events:[],state:'running'})
    results()
  } catch(error) {
    active = false
    notify(error.message,true)
  } finally { $('run').disabled = !graph.current().nodes.length }
}
$('run').onclick = () => run()
$('stop').onclick = async () => {
  if (!active || !confirm('停止当前运行？已生成的文件会保留。')) return
  $('stop').disabled = true
  try { await request('cancel',{},{run:last.id}) }
  catch (e) { $('stop').disabled=false; throw e }
}
