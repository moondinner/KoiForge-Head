import './style.css'
import {$, el, button, icon, project, request, notify, uid, ask, modal, kindIcon, popup, closeMenu,
  choices, download} from './ui.js'
import * as graph from './graph.js'
import * as panels from './panels.js'

const query = new URLSearchParams(location.search)
const pilot = query.has('pilot') ? Object.fromEntries(
  ['project','pilot','look','part','revision'].map(key=>[key,query.get(key)])) : null
const ordinaryStudio = () => window.open('/studio/?'+new URLSearchParams({project}),'_blank','noopener')
const app = {
  file:'', revision:null, files:[], nodes:{}, profile:'', pilot,
  draft() { return {name:app.file,revision:app.revision,profile:app.profile,blueprint:graph.current()} },
}
let tab = 'files', saveTimer, panTimer, loading = false, saving = false
const editor = uid()
const base = () => 'KoiForge.studio.' + project + '.' + (pilot ? 'pilot.'+new URLSearchParams(pilot)+'.' : '')
const cache = (type, file=app.file) => base() + type + '.' + (pilot ? app.context?.file : file)
const strip = name => name?.replace(/\.json$/i,'') || '未命名工作流'
const leaf = name => strip(name).split('/').pop()
const hooks = {changed, moved, save, search, drop, inspect:panels.inspect,
  preview:panels.preview, run:panels.run, imageSlot:panels.imageSlot}
panels.init(app)
function write(key, value) {
  try {
    if (value === undefined) localStorage.removeItem(key)
    else localStorage.setItem(key,JSON.stringify(value))
  } catch { notify('浏览器草稿空间不足，请手动保存工作流',true) }
}
function read(key) {
  try { return JSON.parse(localStorage.getItem(key)) } catch { return null }
}
function persist() {
  if (!graph.current()) return
  if (graph.dirty()) write(cache('draft'),{...app.draft(),editor,untitled:app.untitled})
}
function changed() {
  clearTimeout(saveTimer)
  if (graph.dirty()) saveTimer = setTimeout(persist,400)
  else if (read(cache('draft'))?.editor === editor) write(cache('draft'),undefined)
}
function moved() {
  clearTimeout(panTimer)
  panTimer = setTimeout(() => write(cache('view'),graph.view()),380)
}
function beforeSwitch() {
  if (panels.uploading()) { notify('请等待素材上传完成',true); return false }
  if (saving || loading) return false
  if (graph.dirty() && !confirm('工作流有未保存的修改，暂存在当前浏览器中并切换？')) return false
  if (graph.current()) {
    clearTimeout(saveTimer)
    clearTimeout(panTimer)
    persist()
    write(cache('view'),graph.view())
  }
  return true
}
window.addEventListener('beforeunload',e => {
  if (graph.dirty()) {
    persist()
    e.preventDefault()
    e.returnValue = ''
  }
})
function title() {
  const scope = app.context
  const name = scope ? [scope.role,scope.look,leaf(scope.file),scope.subtitle].filter(Boolean).join(' · ') : leaf(app.file)
  $('fileTitle').textContent = name
  $('fileTitle').title = scope ? name : strip(app.file)
  document.title = name + ' · ' + app.name + ' · KoiForge'
}
function activate(doc, saved=true, resetView=false) {
  clearTimeout(saveTimer)
  clearTimeout(panTimer)
  panels.close()
  app.file = doc.name
  app.revision = doc.revision ?? null
  app.untitled = !!doc.untitled
  title()
  write(base()+'last',app.file)
  const draft = saved && read(cache('draft'))
  graph.open(doc.blueprint,app.nodes,hooks,saved,resetView ? null : read(cache('view')))
  panels.replay()
  $('save').disabled = false
  $('loading').hidden = true
  list()
  if (draft && draft.profile === app.profile && JSON.stringify(draft.blueprint)!==JSON.stringify(doc.blueprint)) {
    notify('发现本机未保存的草稿',false,['恢复草稿',()=>{
      if ((pilot || draft.name === app.file) && !graph.dirty()) activate(draft,false)
    }])
  }
}
async function loadPilot() {
  if (Object.values(pilot).some(v=>!v)) throw Error('角色入口参数不完整，请返回角色页重新打开')
  const scope = await request('/api/character-pilot/workflow',undefined,pilot)
  const {file,role,look,patch} = scope
  const doc = scope.graph ? {revision:'scoped',blueprint:scope.graph}
                          : await request('load',{},{profile:app.profile,name:file,original:false})
  if (!doc.revision) throw Error('缺少角色模块的头壳蓝图，请先核对项目')
  if (scope.keep) {
    // Character drafts evaluate only the selected production branch.
    const keep = new Set(scope.keep)
    doc.blueprint.nodes = doc.blueprint.nodes.filter(n=>keep.has(n.id))
    doc.blueprint.links = doc.blueprint.links.filter(l=>keep.has(l.to.node) && keep.has(l.from.node))
    doc.blueprint.frames = []
    doc.blueprint.vars = {}
  }
  const nodes = new Map(doc.blueprint.nodes.map(n=>[n.id,n]))
  for (const n of nodes.values()) {
    const spec = app.nodes[n.type]
    if (spec.package !== 'koiforge_m0_upload') continue
    for (const [key,pin] of Object.entries(spec.inputs)) {
      if (pin.placeholder === '上传原图') n.data[key] = ''
    }
    if (n.type === 'KFM0Pair' || n.type === 'KFM0Source') {
      Object.assign(n.data,{mode:'离线制作与复用',batch:'',max_requests:0})
    }
  }
  for (const [id,values] of Object.entries(patch)) {
    const n = nodes.get(id)
    if (!n || Object.keys(values).some(key=>!Object.hasOwn(app.nodes[n.type].inputs,key))) {
      throw Error('角色模块参数与蓝图不匹配，请返回角色页核对版本')
    }
    Object.assign(n.data,values)
  }
  app.context = scope
  // A scoped name also prevents replaying the shared template's last run on this graph.
  const name = scope.name || role+' · '+look+'/'+leaf(file)+'.json'
  activate({name,blueprint:doc.blueprint})
}
async function load(name,original=false,initial=false) {
  if (!initial && !beforeSwitch()) return
  loading = true
  try {
    const doc = await request('load',{},{profile:app.profile,name,original})
    activate(doc,true,original)
    if (original) notify('已打开原始工作流，保存时将创建蓝图副本')
  } finally { loading=false }
}
function make(name, untitled=false) {
  const file = strip(name) + '.json'
  const bp = {format:'koiforge/head@1', id:uid(),name:strip(file),nodes:[],links:[],frames:[],vars:[]}
  activate({name:file,blueprint:bp,untitled},untitled,true)
}
function fresh() {
  if (!app.profile || !beforeSwitch()) return
  ask('新建工作流','未命名工作流',name=>{
    if (app.files.some(f=>f.name===strip(name)+'.json')) throw Error('名称已存在')
    make(name)
  })
}
async function storeFile(name, as) {
  if (saving) return
  saving = true
  const old = app.file
  const blueprint = structuredClone(graph.current())
  blueprint.name = strip(name)
  if (as) blueprint.id = uid()
  try {
    const result = await request('save',{...app.draft(),name,blueprint,revision:as?null:app.revision})
    app.file = result.name
    app.revision = result.revision
    app.files = result.files
    app.untitled = false
    const current = graph.current()
    current.name = blueprint.name
    current.id = blueprint.id
    graph.markSaved(JSON.stringify(blueprint))
    for (const file of [old,app.file]) {
      const stored = read(cache('draft',file))
      if (stored?.editor === editor || stored?.blueprint?.id === blueprint.id && stored?.revision === app.revision) {
        write(cache('draft',file),undefined)
      }
    }
    write(base()+'last',app.file)
    title()
    list()
    notify('已保存到项目 · ' + strip(app.file))
  } finally { saving=false }
}
function save(as = false) {
  if (panels.uploading()) return notify('请等待素材上传完成再保存',true)
  if (!graph.current() || saving || loading) return
  if (pilot) {
    const name = strip(app.file) + (app.revision ? ' 副本' : '')
    return ask('另存角色工作流',name,value=>storeFile(strip(value)+'.json',true),
      '将另存到项目的 blueprints 目录，保留原工作流。可在普通工作台打开副本。')
  }
  const duplicate = !app.revision && app.files.some(f=>f.name===app.file && f.native)
  if (as || duplicate || app.untitled) {
    const init = strip(app.file)+(as || duplicate?' 副本':'')
    ask('另存工作流',init,name=>storeFile(strip(name)+'.json',true),'将写入本项目的 blueprints 目录。')
  } else return storeFile(app.file,false)
}
function exportFlow() {
  if (!graph.current()) return
  const url = URL.createObjectURL(new Blob([JSON.stringify(graph.current(),null,2)],{type:'application/json'}))
  download(url,leaf(app.file)+'.json')
  setTimeout(()=>URL.revokeObjectURL(url),5000)
}
async function drop(file,pos) {
  if (!file || !app.profile) return
  if (file.type.startsWith('image/') && graph.current()) {
    graph.add('LoadImage',pos)
    return panels.upload(graph.one(),file)
  }
  if (pilot) return notify('请在普通工作台导入其他工作流',false,['打开普通工作台',ordinaryStudio])
  if (!beforeSwitch()) return
  if (!file.name.endsWith('.json') || file.size>8*1024*1024) return notify('请选择小于 8 MiB 的 JSON 工作流',true)
  const flow = await request('import',JSON.parse(await file.text()),{name:file.name,profile:app.profile})
  activate({name:file.name,blueprint:flow},false,true)
}
function nodeList(value, onClick, compact=false) {
  const list = el('div','nodeList')
  const query = value.trim().toLowerCase()
  const groups = new Map()
  for (const [type,spec] of Object.entries(app.nodes)) {
    if (![type,spec.title,spec.category,spec.package].join(' ').toLowerCase().includes(query)) continue
    const cat = spec.category.replace(/^KoiForge\//,'')
    if (!groups.has(cat)) groups.set(cat,[])
    groups.get(cat).push([type,spec])
  }
  for (const [name,items] of groups) {
    const group = el('details')
    group.open = !!query || compact || groups.size<7 || name==='基础'
    const summary = el('summary','',name)
    summary.append(el('small','',items.length))
    group.append(summary)
    for (const [type,spec] of items) {
      const entry = button(spec.title,kindIcon(type),()=>onClick(type),'entry')
      entry.dataset.nodeType=type
      entry.draggable=true
      entry.title=spec.title+' · '+type+(spec.description?'\n'+spec.description:'')
      entry.ondragstart = e=>e.dataTransfer.setData('application/x-kf-node',type)
      group.append(entry)
    }
    list.append(group)
  }
  if (!groups.size) list.append(el('p','hint','没有匹配的节点'))
  return list
}
function list() {
  const container = $('libraryList')
  const q = $('filter').value.trim().toLowerCase()
  if (tab==='nodes') {
    container.replaceChildren(nodeList(q, type=>graph.add(type)))
    return
  }
  if (pilot) {
    container.replaceChildren()
    if (!app.context) return
    const {file,role,look,subtitle} = app.context
    container.append(el('div','section',role+' · '+look))
    if (file.toLowerCase().includes(q)) {
      container.append(button(leaf(file),'Workflow',()=>index(true),'entry file active'))
    }
    container.append(el('p','hint',subtitle),el('p','hint','本页只编辑当前角色模块。切换模块请返回角色页。'))
    return
  }
  const fragment = document.createDocumentFragment()
  let section
  for (const f of app.files) {
    if (!f.name.toLowerCase().includes(q)) continue
    const path = f.name.split('/').slice(0,-1).join(' / ') || '项目工作流'
    if (section!==path) {
      const label = el('div','section')
      label.append(icon('FolderOpen'),el('span','',path))
      fragment.append(label)
      section=path
    }
    const entry = button(leaf(f.name),'Workflow',()=>load(f.name),'entry file')
    entry.title=strip(f.name)
    entry.dataset.name=f.name
    if (!f.native) entry.append(el('small','','原件'))
    if (f.name===app.file) entry.classList.add('active')
    fragment.append(entry)
  }
  if (!fragment.childNodes.length) fragment.append(el('p','hint',q?'没有匹配的工作流':'新建或导入一个工作流'))
  container.replaceChildren(fragment)
}
function switchTab(value) {
  tab=value
  $('filter').value=''
  $('filter').placeholder=tab==='files'?'搜索工作流':'搜索节点'
  $('workflows').classList.toggle('on',tab==='files')
  $('palette').classList.toggle('on',tab==='nodes')
  list()
}
function search(pos) {
  const input = el('input')
  input.placeholder='搜索节点名称或类型'
  input.type='search'
  input.ariaLabel='搜索并添加节点'
  const label = el('label','search')
  label.append(icon('Search'),input)
  const contents = el('div','searchOptions')
  const redraw = ()=>contents.replaceChildren(nodeList(input.value,type=>{ closeMenu(); graph.add(type,pos) },true))
  input.oninput = redraw
  input.onkeydown = e=>{
    if (e.key==='Enter') contents.querySelector('.entry')?.click()
  }
  redraw()
  popup(pos.x,pos.y,[label,contents])
  input.focus()
}
function help() {
  const body = modal('快捷键与操作')
  const box = el('div','shortcuts')
  for (const [key,action] of [
    ['双击空白 / Tab','搜索并添加节点'],['拖动空白 / 空格','平移画布'],['滚轮 / F','缩放 / 适应画布'],
    ['Shift + 拖动','框选节点'],['单击节点','编辑参数'],['拖动端口','连接输入与输出'],
    ['点击连线 / 右键端口','断开连接'],['右键节点','运行至此、重命名、复制'],
    ['Ctrl + C / V / D','复制 / 粘贴 / 创建副本'],['Ctrl + Z / Y','撤销 / 重做'],
    ['Ctrl + S','保存蓝图'],['Ctrl + Enter','运行工作流'],['Delete','删除所选节点'],
  ]) box.append(el('kbd','',key),el('span','',action))
  body.append(box)
}
async function index(refresh=false) {
  if (loading || saving) return
  if (refresh && !beforeSwitch()) return
  loading = true
  $('loading').hidden=false
  try {
    const data = await request('index',{},{refresh:refresh || /^(K0|V9|PS)-/.test(pilot?.part)})
    Object.assign(app,data)
    graph.setSchema(app.nodes)
    $('project').textContent=app.name
    $('project').title=app.name
    list()
    if (pilot) {
      await loadPilot()
      if (data.job?.name === app.file) panels.resume(data.job)
      if (app.warnings.length) notify(app.warnings.join(' · '),true)
      return
    }
    const recent = read(base()+'last')
    const remembered = read(cache('draft',recent))
    const choice = app.files.find(f=>f.name===recent) || app.files.find(f=>f.name.startsWith('M0 ')) || app.files[0]
    if (remembered?.profile === app.profile && !app.files.some(f=>f.name===recent)) activate(remembered,false)
    else if (choice) await load(choice.name,false,true)
    else make('未命名工作流',true)
    panels.resume(data.job)
    if (app.warnings.length) notify(app.warnings.join(' · '),true)
  } catch(error) {
    $('loading').hidden=true
    notify(error.message,true,['重试',()=>index()])
    if (!pilot && !graph.current() && app.profile) make('未命名工作流',true)
    if (!app.profile || pilot && !graph.current()) {
      $('zero').hidden=false
      $('zero').replaceChildren(el('h2','',pilot?'无法打开角色工作流':'工作台未连接'),el('p','',error.message),
        button('返回项目库','ArrowUpRight',()=>location.href='/','primary'))
    }
  } finally { loading=false }
}

$('workflows').onclick=()=>switchTab('files')
$('palette').onclick=()=>switchTab('nodes')
$('newFile').onclick=fresh
$('filter').oninput=list
$('import').onclick=()=>$('importFile').click()
$('importFile').onchange=e=>{const file=e.target.files[0];e.target.value='';return drop(file)}
if (pilot) {
  $('newFile').hidden = true
  $('import').replaceChildren(icon('ArrowUpRight'),'打开普通工作台')
  $('import').onclick = ordinaryStudio
  $('save').querySelector('span').textContent = '另存'
  $('save').title = '另存角色工作流 · Ctrl S'
}
$('refresh').onclick=()=>index(true)
$('save').onclick=()=>save()
$('help').onclick=help
$('more').onclick=e=>{
  if (!app.profile) return
  const rect=e.currentTarget.getBoundingClientRect()
  const item=!pilot && app.files.find(f=>f.name===app.file)
  choices(rect.left-130,rect.bottom+5,[
    pilot ? ['打开普通工作台','ArrowUpRight',ordinaryStudio] : ['新建工作流','FilePlus2',fresh],
    ['另存为…','Copy',()=>save(true)],['导出蓝图','Download',exportFlow],
    !pilot && ['导入工作流','FileInput',()=>$('importFile').click()],
    item?.original && ['打开 ComfyUI 原件','History',()=>load(item.name,true)],
    item && ['重新读取磁盘版本','RefreshCw',()=>{
      if (graph.dirty() && !confirm('放弃本窗口的修改并重新打开磁盘版本？')) return
      clearTimeout(saveTimer)
      write(cache('draft'),undefined)
      return load(item.name,false,true)
    }],
    ['打开蓝图目录','FolderOpen',()=>request('/api/'+project+'/blueprints',{})],
    ['键盘快捷键','Keyboard',help],
  ])
}
$('toggleLibrary').onclick=()=>{ $('library').hidden=!$('library').hidden }
if (innerWidth<760) $('library').hidden=true
index()
