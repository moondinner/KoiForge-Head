import * as canvas from './canvas.js'
import {$, el, button, icon, uid, pinColor, kindIcon, choices, notify, closeMenu, ask} from './ui.js'

const viewport = $('bpCanvas')
const world = $('bpWorld')
const imageTypes = new Set(['LoadImage', 'PreviewImage', 'Preview3D', 'PreviewAny', 'SaveImage'])
const editable = target => !!target.closest('input,select,textarea,button,a,[contenteditable]')
const svg = name => document.createElementNS('http://www.w3.org/2000/svg', name)
const selected = new Set()
const undo = [], redo = []
let graph, callbacks, schema, area, holding, drag, lastFrame, wheelFrame, wheel = 0, panMode = false
let clipboard, original = '', initialView = true
let outputs = new Map()
const byId = canvas.nodeById
const center = () => {
  const r = viewport.getBoundingClientRect()
  return {x: r.left + r.width / 2, y: r.top + r.height / 2}
}
const card = id => $('n-' + id)
const isControl = n => n.type === 'branch' || n.type === 'start'
export const current = () => graph
export const dirty = () => graph && original !== JSON.stringify(graph)
export const one = () => selected.size === 1 ? byId([...selected][0]) : null
export function setSchema(spec) { schema = spec }
export function markSaved(serialized = JSON.stringify(graph)) {
  original = serialized
  updateState()
}
export function view() {
  return {x: canvas.bpPan.x, y: canvas.bpPan.y, zoom: canvas.bpZoom}
}

function updateState() {
  $('undo').disabled = !undo.length
  $('redo').disabled = !redo.length
  $('run').disabled = !graph.nodes.length
  $('stats').textContent = graph.nodes.length + ' 个节点  ·  ' + graph.links.length + ' 条连线'
  $('dirty').textContent = dirty() ? '未保存' : ''
  callbacks.changed()
}
function remember(before) {
  if (before === JSON.stringify(graph)) return
  undo.push(before)
  if (undo.length > 75) undo.shift()
  redo.length = 0
  updateState()
}
export function change(fn, refresh = true) {
  const before = JSON.stringify(graph)
  fn()
  remember(before)
  if (refresh) render()
}
function restore(from, to) {
  if (!from.length || !graph) return
  to.push(JSON.stringify(graph))
  graph = {...JSON.parse(from.pop()),id:graph.id,name:graph.name}
  useGraph()
  select([])
  render()
  updateState()
  callbacks.inspect(null)
}
function useGraph() {
  canvas.useCanvas(graph, syncView, (node, key) => pinColor(portType(node, 'out', key)))
}
export function open(flow, spec, hooks, saved = true, savedView = null) {
  graph = flow
  callbacks = hooks
  schema = spec
  undo.length = redo.length = 0
  outputs = new Map()
  original = saved ? JSON.stringify(flow) : ''
  selected.clear()
  useGraph()
  initialView = true
  // Match the DOM transform to the camera before the first port measurements.
  canvas.applyBpTransform()
  render()
  if (savedView && [savedView.x, savedView.y, savedView.zoom].every(Number.isFinite)) {
    canvas.setView(savedView.x, savedView.y, savedView.zoom)
  } else {
    canvas.fitView()
    // Begin at the entry node when a fit would make the labels illegible.
    if (canvas.bpZoom < .67 && graph.nodes.length) {
      const first = graph.nodes.find(n => n.type === 'start') || graph.nodes[0]
      const zoom = Math.min(.91, Math.max(.65, (viewport.clientWidth-70)/(first.width||300)))
      canvas.setView(44-first.x*zoom,52-first.y*zoom,zoom)
    }
  }
  initialView = false
  updateState()
}
function select(ids) {
  for (const id of selected) card(id)?.classList.remove('selected')
  selected.clear()
  for (const id of ids) {
    if (!byId(id)) continue
    selected.add(id)
    card(id)?.classList.add('selected')
  }
}
export function focus(id) {
  const n = byId(id)
  if (!n) return
  const zoom = Math.max(.72, Math.min(1, (viewport.clientHeight - 120) / card(id).offsetHeight))
  canvas.setView(viewport.clientWidth / 2 - (n.x + card(id).offsetWidth / 2) * zoom,
    viewport.clientHeight / 2 - (n.y + card(id).offsetHeight / 2) * zoom, zoom)
  select([id])
}
export function portType(n, dir, key) {
  if (['exec', 'true', 'false'].includes(key) && (dir === 'out' || key === 'exec')) return 'EXEC'
  const spec = schema[n.type]
  return (dir === 'out' ? spec.outputs : spec.inputs)[key]?.type
}
function port(n, dir, key, label, required) {
  const type = portType(n, dir, key)
  const row = el('div', 'port ' + dir + ' t-' + pinColor(type))
  const handle = el('span', 'pin')
  Object.assign(handle.dataset, {node: n.id, key, dir})
  const used = graph.links.some(l => {
    const end = dir === 'out' ? l.from : l.to
    return end.node === n.id && end.key === key
  })
  handle.classList.toggle('linked', used)
  row.title = label + ' · ' + type + (dir === 'in' && !required ? ' · 可选' : '') + (used ? ' · 右键断开' : '')
  row.append(handle, el('span', 'portLabel', label))
  return row
}
function drawNode(n, showExec) {
  const spec = schema[n.type]
  const node = el('article', 'node')
  node.id = 'n-' + n.id
  node.dataset.node = n.id
  node.dataset.type = n.type
  node.style.width = (n.width || 300) + 'px'
  place(node, n)
  node.classList.toggle('selected', selected.has(n.id))
  node.classList.toggle('sink', spec.sink || imageTypes.has(n.type))
  const head = el('div', 'nodeHead')
  const label = el('b', '', n.title)
  head.title = n.title + ' · ' + n.type
  head.append(icon(kindIcon(n.type)), label, el('span', 'nodeStatus'))
  head.append(button('节点操作', 'Ellipsis', e => nodeMenu(n, e.clientX, e.clientY), 'icon'))
  node.append(head)
  const ports = el('div', 'ports')
  const left = el('div'), right = el('div')
  if (showExec) {
    if (n.type !== 'start') left.append(port(n, 'in', 'exec', '执行'))
    if (n.type === 'branch') {
      right.append(port(n, 'out', 'true', '是'), port(n, 'out', 'false', '否'))
    } else right.append(port(n, 'out', 'exec', '完成'))
  }
  const params = [], uploads = []
  for (const [k, p] of Object.entries(spec.inputs)) {
    const linked = graph.links.some(l => l.to.node === n.id && l.to.key === k)
    if (!('default' in p) || linked || n.pins?.includes(k)) {
      left.append(port(n, 'in', k, k, p.required))
    }
    if ('default' in p && !linked) {
      if (spec.package === 'koiforge_m0_upload' && p.placeholder === '上传原图') uploads.push(k)
      else params.push([k, p])
    }
  }
  for (const [k, p] of Object.entries(spec.outputs)) right.append(port(n, 'out', k, p.label))
  if (left.childElementCount || right.childElementCount) {
    ports.append(left, right)
    node.append(ports)
  }
  if (uploads.length) {
    const slots = el('div','m0Slots')
    for (const k of uploads) slots.append(callbacks.imageSlot(n,k))
    node.append(slots)
  }
  if (params.length) {
    const fields = el('div', 'summaries')
    for (const [k, p] of params.slice(0, 3)) {
      const field = el('button', 'summary')
      const val = n.data[k] ?? p.default
      const value = typeof val === 'boolean' ? (val ? '开启' : '关闭') : String(val) || '未填写'
      field.append(el('span', '', k), el('b', '', value.slice(0, 70)))
      field.title = k + ' · ' + value.slice(0, 260)
      field.onclick = () => { select([n.id]); callbacks.inspect(n, k) }
      fields.append(field)
    }
    if (params.length > 3) fields.append(button('全部 ' + params.length + ' 项参数', 'SlidersHorizontal',
      () => { select([n.id]); callbacks.inspect(n) }, 'allParams'))
    node.append(fields)
  }

  if (imageTypes.has(n.type)) {
    const slot = el('div', 'slot')
    callbacks.preview(n, outputs.get(n.id)?.views || [], slot)
    if (slot.childNodes.length) node.append(slot)
  }
  applyStatus(node, outputs.get(n.id))
  return node
}
function applyStatus(element, state) {
  element.dataset.state = state?.state || ''
  const label = element.querySelector('.nodeStatus')
  label.replaceChildren()
  if (state) label.append(icon(({running:'LoaderCircle', done:'CircleCheck', error:'CircleAlert',
    blocked:'Minus', cancelled:'Square'})[state.state]))
}
export function result(id, state, link) {
  if (!id) {
    outputs.clear()
    canvas.highlightLink(null)
    render()
    return
  }
  outputs.set(id, state)
  canvas.highlightLink(link || null)
  if (byId(id)) {
    if (state.views?.length) redraw(id)
    else applyStatus(card(id), state)
  }
}
function showExecs() {
  return graph.nodes.some(isControl) || graph.links.some(l => l.to.key === 'exec')
}
export function redraw(id) {
  if (!card(id)) return
  card(id).replaceWith(drawNode(byId(id), showExecs()))
  canvas.pinWorldReset()
  canvas.renderLinks()
  renderMap()
}
function render() {
  const showExec = showExecs()
  $('zero').hidden = !!graph.nodes.length
  $('frames').replaceChildren(...graph.frames.map(f => {
    const frame = el('div', 'frame', f.title)
    Object.assign(frame.style, {width: f.w + 'px', height: f.h + 'px'})
    place(frame, f)
    return frame
  }))
  $('nodes').replaceChildren(...graph.nodes.map(n => drawNode(n, showExec)))
  canvas.pinWorldReset()
  canvas.renderLinks()
  renderMap()
}
function place(item, n) {
  item.style.transform = 'translate(' + n.x + 'px,' + n.y + 'px)'
}
function renderMap() {
  $('minimap').hidden = graph.nodes.length < 2
  if (graph.nodes.length < 2) { area = null; return }
  const rects = graph.nodes.map(n => ({...n, w:card(n.id).offsetWidth, h:card(n.id).offsetHeight}))
  const x = Math.min(...rects.map(n => n.x)), y = Math.min(...rects.map(n => n.y))
  const w = Math.max(...rects.map(n => n.x + n.w)) - x, h = Math.max(...rects.map(n => n.y + n.h)) - y
  const scale = Math.min(144 / w, 80 / h)
  area = {scale, x: x + w / 2 - 80 / scale, y: y + h / 2 - 48 / scale,
    width: viewport.clientWidth, height: viewport.clientHeight}
  $('mapNodes').replaceChildren(...rects.map(r => {
    const rect = svg('rect')
    for (const [key, val] of Object.entries({x:(r.x-area.x)*scale, y:(r.y-area.y)*scale, width:r.w*scale,
      height:r.h*scale, rx:1, fill:schema[r.type].sink ? '#809d9d' : '#405f66'})) rect.setAttribute(key, val)
    return rect
  }))
  moveMap()
}
function moveMap() {
  if (!area) return
  const ratio = area.scale / canvas.bpZoom
  const left = -canvas.bpPan.x*ratio-area.x*area.scale, top = -canvas.bpPan.y*ratio-area.y*area.scale
  $('mapView').style.transform = 'translate(' + left + 'px,' + top + 'px) scale(' +
    (area.width*ratio) + ',' + (area.height*ratio) + ')'
}
function syncView() {
  const pct = Math.round(canvas.bpZoom * 100) + '%'
  if ($('btnZoomReset').textContent !== pct) $('btnZoomReset').textContent = pct
  moveMap()
  if (!initialView) callbacks.moved()
}
$('minimap').onpointerdown = e => {
  if (!area) return
  const r = $('minimap').getBoundingClientRect()
  const z = canvas.bpZoom
  canvas.setView(area.width / 2 - ((e.clientX-r.left)/area.scale + area.x)*z,
    area.height / 2 - ((e.clientY-r.top)/area.scale + area.y)*z, z)
}
new ResizeObserver(() => { if (graph) renderMap() }).observe(viewport)

function disconnect(pin) {
  change(() => {
    graph.links = graph.links.filter(l => {
      const end = pin.dir === 'out' ? l.from : l.to
      return end.node !== pin.node || end.key !== pin.key
    })
  })
  callbacks.inspect(one())
}
function connect(a, b) {
  if (a.dir === 'in') [a,b] = [b,a]
  if (a.dir !== 'out' || b.dir !== 'in' || a.node === b.node) return notify('请连接不同节点的输出与输入', true)
  const from = portType(byId(a.node), a.dir, a.key), to = portType(byId(b.node), b.dir, b.key)
  if (from !== to && ([from, to].includes('EXEC') || ![from, to].includes('*'))) {
    return notify('类型不匹配 · ' + from + ' → ' + to, true)
  }
  const visited = new Set()
  function cycle(id) {
    if (a.node === id) return true
    if (visited.has(id)) return false
    visited.add(id)
    return graph.links.some(l => l.from.node === id && (l.to.key === 'exec') === (to === 'EXEC') && cycle(l.to.node))
  }
  if (cycle(b.node)) return notify('这条线会形成循环', true)
  change(() => {
    graph.links = graph.links.filter(l => !(l.to.node === b.node && l.to.key === b.key &&
        (b.key !== 'exec' || l.from.node === a.node && l.from.key === a.key)))
    graph.links.push({id: uid(), from:{node:a.node,key:a.key}, to:{node:b.node,key:b.key}})
  })
  if (one()) callbacks.inspect(one())
}
function remove() {
  if (!selected.size) return
  change(() => {
    graph.nodes = graph.nodes.filter(n => !selected.has(n.id))
    graph.links = graph.links.filter(l => !selected.has(l.from.node) && !selected.has(l.to.node))
    selected.clear()
  })
  callbacks.inspect(null)
}
function copy() {
  if (selected.size) clipboard = structuredClone({
    nodes:graph.nodes.filter(n => selected.has(n.id)),
    links:graph.links.filter(l => selected.has(l.from.node) && selected.has(l.to.node)),
  })
}
function paste(offset = 38) {
  if (!clipboard) return
  const ids = new Map()
  const {nodes, links} = structuredClone(clipboard)
  for (const n of nodes) {
    if (!schema[n.type]) return notify('项目未启用这个节点', true)
    ids.set(n.id, uid())
    n.id = ids.get(n.id)
    n.x += offset
    n.y += offset
  }
  change(() => {
    graph.nodes.push(...nodes)
    for (const l of links) {
      l.id = uid()
      l.from.node = ids.get(l.from.node)
      l.to.node = ids.get(l.to.node)
      graph.links.push(l)
    }
    select([...ids.values()])
  })
  copy()
  callbacks.inspect(one())
}
export function nodeMenu(n, x, y) {
  if (!selected.has(n.id)) select([n.id])
  choices(x,y, [
    ['编辑参数', 'Settings2', () => { select([n.id]); callbacks.inspect(n) }],
    !isControl(n) && ['运行至此节点', 'Play', () => callbacks.run(n.id)],
    ['定位节点', 'Focus', () => focus(n.id)],
    ['重命名', 'Pencil', () => ask('重命名节点', n.title, value => {
      change(() => { n.title=value })
      callbacks.inspect(one())
    })],
    ['复制节点', 'Copy', () => { copy(); paste() }],
    ['删除所选', 'Trash2', remove],
  ])
}
export function add(type, pos = center()) {
  if (!graph) return
  const spec = schema[type], pt = canvas.screenToWorld(pos.x,pos.y)
  const data = Object.fromEntries(Object.entries(spec.inputs).filter(([,p]) => 'default' in p).map(([k,p]) => [k,p.default]))
  const n = {id:uid(),type,title:spec.title,x:Math.round(pt.x-150),y:Math.round(pt.y-66),data}
  while (graph.nodes.some(s => Math.abs(s.x-n.x)<24 && Math.abs(s.y-n.y)<24)) {
    n.x += 46
    n.y += 60
  }
  change(() => {
    graph.nodes.push(n)
    selected.clear()
    selected.add(n.id)
  })
  callbacks.inspect(n)
}

function begin(e) {
  const t = e.target
  if (!graph || drag || t.closest('.floating') || editable(t) || e.button === 2) return
  const pin = t.closest('.pin'), holder = t.closest('.node'), zoom = canvas.bpZoom
  const x = e.clientX, y = e.clientY
  const mode = e.button === 1 || holding || panMode ? 'pan' : pin ? 'link' :
    holder ? 'move' : e.shiftKey ? 'box' : 'pan'
  if (e.button === 0 && t.closest('.bp-link') && !holding && !panMode) {
    const id = t.dataset.link
    change(() => { graph.links = graph.links.filter(l => l.id !== id) })
    callbacks.inspect(one())
    return
  }
  e.preventDefault()
  viewport.focus({preventScroll:true})
  const bounds = viewport.getBoundingClientRect()
  drag = {mode,x,y,zoom,bounds,id:e.pointerId,pan:{...canvas.bpPan}}
  if (mode === 'link') {
    drag.pin = {...pin.dataset}
    drag.start = canvas.portPos(drag.pin.node, drag.pin.dir, drag.pin.key)
    viewport.classList.add('linking')
  } else if (mode === 'move') {
    const id = holder.dataset.node
    if (e.shiftKey || e.ctrlKey) {
      select(selected.has(id) ? [...selected].filter(i => i !== id) : [...selected, id])
    } else if (!selected.has(id)) select([id])
    drag.items = [...selected].map(i => ({node: byId(i), x:byId(i).x, y:byId(i).y, card:card(i)}))
    drag.before = JSON.stringify(graph)
  } else if (mode === 'box') {
    $('marquee').hidden = false
  } else viewport.classList.add('grabbing')
  viewport.setPointerCapture(e.pointerId)
}
function step(e) {
  const d = drag
  if (!d) return
  const dx = e.clientX-d.x, dy = e.clientY-d.y
  if (!d.moved && Math.abs(dx) + Math.abs(dy) < 3) return
  d.moved = true
  if (d.mode === 'pan') {
    canvas.setView(d.pan.x+dx, d.pan.y+dy, d.zoom)
  } else if (d.mode === 'move') {
    for (const {node,x,y,card} of d.items) {
      node.x = Math.round(x+dx/d.zoom)
      node.y = Math.round(y+dy/d.zoom)
      place(card,node)
    }
    canvas.renderLinks(selected)
  } else if (d.mode === 'link') {
    const point = {x:(e.clientX-d.bounds.left-d.pan.x)/d.zoom, y:(e.clientY-d.bounds.top-d.pan.y)/d.zoom}
    const path = d.pin.dir === 'out' ? canvas.linkD(d.start,point) : canvas.linkD(point,d.start)
    $('connecting').setAttribute('d', path)
  } else {
    Object.assign($('marquee').style, {left:Math.min(d.x,e.clientX)-d.bounds.left+'px',
      top:Math.min(d.y,e.clientY)-d.bounds.top+'px', width:Math.abs(dx)+'px', height:Math.abs(dy)+'px'})
  }
}
function finish(e, cancel = false) {
  if (!drag || e.pointerId !== drag.id) return
  cancelAnimationFrame(lastFrame)
  lastFrame = null
  const d = drag
  if (!cancel) step(e)
  drag = null
  viewport.classList.remove('grabbing','linking')
  viewport.releasePointerCapture(e.pointerId)
  $('marquee').hidden = true
  $('connecting').removeAttribute('d')
  if (d.mode === 'move') {
    if (cancel) {
      for (const {node,x,y} of d.items) Object.assign(node,{x,y})
      render()
    } else if (d.moved) {
      remember(d.before)
      renderMap()
    } else callbacks.inspect(one())
  } else if (!cancel && d.mode === 'link') {
    const target = document.elementFromPoint(e.clientX,e.clientY)?.closest('.pin')
    if (target && d.moved) connect(d.pin, target.dataset)
  } else if (!cancel && d.mode === 'box' && d.moved) {
    const a = canvas.screenToWorld(d.x,d.y), b = canvas.screenToWorld(e.clientX,e.clientY)
    select(graph.nodes.filter(n => n.x < Math.max(a.x,b.x) && n.y < Math.max(a.y,b.y)
      && n.x + card(n.id).offsetWidth > Math.min(a.x,b.x) && n.y + card(n.id).offsetHeight > Math.min(a.y,b.y)).map(n=>n.id))
    callbacks.inspect(one())
  } else if (!d.moved && !cancel && e.button === 0) {
    select([])
    callbacks.inspect(null)
  }
}
viewport.onpointerdown = begin
viewport.onpointermove = e => {
  if (!drag || e.pointerId !== drag.id) return
  drag.latest = e
  if (!lastFrame) lastFrame = requestAnimationFrame(() => {
    lastFrame = null
    if (drag?.latest) step(drag.latest)
  })
}
viewport.onpointerup = e => finish(e)
viewport.onpointercancel = e => finish(e,true)
viewport.oncontextmenu = e => {
  e.preventDefault()
  if (!graph || e.target.closest('.floating')) return
  const pin = e.target.closest('.pin'), node = e.target.closest('.node')
  if (pin) disconnect(pin.dataset)
  else if (node) nodeMenu(byId(node.dataset.node),e.clientX,e.clientY)
  else callbacks.search({x:e.clientX,y:e.clientY})
}
viewport.ondblclick = e => {
  if (graph && !e.target.closest('.node,.floating,.bp-link')) callbacks.search({x:e.clientX,y:e.clientY})
}
viewport.addEventListener('wheel', e => {
  e.preventDefault()
  if (!graph || drag) return
  wheel = Math.min(500, Math.max(-500, wheel + e.deltaY * (e.deltaMode ? 28 : 1)))
  if (!wheelFrame) wheelFrame = requestAnimationFrame(() => {
    canvas.edZoomAt(Math.exp(-wheel * .00145),e.clientX,e.clientY)
    wheel = 0
    wheelFrame = null
  })
}, {passive:false})
viewport.ondragover = e => e.preventDefault()
viewport.ondrop = e => {
  e.preventDefault()
  const type = e.dataTransfer.getData('application/x-kf-node')
  if (Object.hasOwn(schema, type)) add(type,{x:e.clientX,y:e.clientY})
  else if (e.dataTransfer.files.length) callbacks.drop(e.dataTransfer.files[0], {x:e.clientX,y:e.clientY})
}
function hand(active) {
  panMode = active
  $('select').classList.toggle('on',!active)
  $('hand').classList.toggle('on',active)
  viewport.classList.toggle('hand',active)
}
function zoom(factor) {
  if (!graph) return
  const {x,y} = center()
  canvas.edZoomAt(factor,x,y)
}
$('undo').onclick = () => restore(undo,redo)
$('redo').onclick = () => restore(redo,undo)
$('minus').onclick = () => zoom(1/1.2)
$('plus').onclick = () => zoom(1.2)
$('btnZoomReset').onclick = () => zoom(1/canvas.bpZoom)
$('fit').onclick = () => { if (graph) canvas.fitView() }
$('hand').onclick = () => hand(true)
$('select').onclick = () => hand(false)
$('add').onclick = $('addFirst').onclick = () => { if (graph) callbacks.search(center()) }
window.addEventListener('keydown', e => {
  if ($('modal').open || !graph) return
  if (e.key === 'Escape') {
    closeMenu()
    if (drag) finish({pointerId:drag.id},true)
    else { select([]); callbacks.inspect(null) }
    viewport.focus()
    return
  }
  if (e.ctrlKey || e.metaKey) {
    if (e.key.toLowerCase() === 's') {
      e.preventDefault()
      document.activeElement.blur()
      callbacks.save(e.shiftKey)
      return
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      document.activeElement.blur()
      callbacks.run()
      return
    }
  }
  if (editable(e.target) && e.target.tagName !== 'BUTTON' || drag) return
  const key = e.key.toLowerCase()
  if (e.ctrlKey || e.metaKey) {
    const action = {a:()=>select(graph.nodes.map(n=>n.id)), c:copy, v:()=>paste(), d:()=>{ copy(); paste() },
      z:()=>$(e.shiftKey?'redo':'undo').click(), y:()=>$('redo').click()}[key]
    if (action) { e.preventDefault(); action() }
  } else if (key === ' ' && e.target.tagName !== 'BUTTON') {
    e.preventDefault()
    holding = true
    viewport.classList.add('hand')
  } else if (key === 'delete' || key === 'backspace') remove()
  else if (key === 'f') canvas.fitView()
  else if (key === 'h') hand(true)
  else if (key === 'v') hand(false)
  else if (key === 'tab' && viewport.contains(e.target)) {
    e.preventDefault()
    callbacks.search(center())
  }
})
function release() { holding = false; hand(panMode) }
window.addEventListener('keyup',e => { if (e.key === ' ') release() })
window.addEventListener('blur',release)
