import {createElement, FishSymbol, ChevronRight, PanelLeft, Undo2, Redo2, Save, Ellipsis, Play,
  Square, ListChecks, Workflow, Boxes, Search, Plus, FileInput, RefreshCw, LoaderCircle, MousePointer2,
  Hand, Minus, Maximize, X, Keyboard, Download, FolderOpen, Upload, Image, Box, FileText, GitBranch,
  CircleCheck, CircleAlert, Trash2, Copy, Focus, LayoutGrid, FilePlus2, Settings2, Clipboard, Clock,
  ArrowUpRight, Database, CircleDot, MessageSquare, SlidersHorizontal, Scan, Layers, Network,
  ChevronDown, History, Archive, PanelRight, Pencil, MoveUpRight} from 'lucide'

const icons = {FishSymbol, ChevronRight, PanelLeft, Undo2, Redo2, Save, Ellipsis, Play,
  Square, ListChecks, Workflow, Boxes, Search, Plus, FileInput, RefreshCw, LoaderCircle, MousePointer2,
  Hand, Minus, Maximize, X, Keyboard, Download, FolderOpen, Upload, Image, Box, FileText, GitBranch,
  CircleCheck, CircleAlert, Trash2, Copy, Focus, LayoutGrid, FilePlus2, Settings2, Clipboard, Clock,
  ArrowUpRight, Database, CircleDot, MessageSquare, SlidersHorizontal, Scan, Layers, Network,
  ChevronDown, History, Archive, PanelRight, Pencil, MoveUpRight}
export const $ = id => document.getElementById(id)
export const uid = () => crypto.randomUUID().replaceAll('-', '')
export const project = new URLSearchParams(location.search).get('project')
export const api = '/api/studio/' + encodeURIComponent(project) + '/'
export const icon = name => createElement(icons[name] || CircleDot, {width: 16, height: 16, 'stroke-width': 1.8})
document.querySelectorAll('[data-icon]').forEach(el => el.replaceWith(icon(el.dataset.icon)))
document.querySelectorAll('button[title]').forEach(el => {
  if (!el.textContent.trim()) el.ariaLabel = el.title
})

export function el(tag, cls = '', text = '') {
  const item = document.createElement(tag)
  if (cls) item.className = cls
  if (text !== '') item.textContent = text
  return item
}
export function button(title, glyph, action, cls = '') {
  const btn = el('button', cls)
  btn.title = title
  btn.ariaLabel = title
  if (glyph) btn.append(icon(glyph))
  if (!btn.classList.contains('icon')) btn.append(el('span', '', title))
  btn.onclick = action
  return btn
}
export async function request(endpoint, data, params = {}) {
  const url = endpoint.startsWith('/') ? endpoint : api + endpoint
  const raw = data instanceof File
  const response = await fetch(url + '?' + new URLSearchParams(params), data === undefined ? {} : {
    method: 'POST',
    headers: {'X-KoiForge': 'lab', 'Content-Type': raw ? 'application/octet-stream' : 'application/json'},
    body: raw ? data : JSON.stringify(data),
  })
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail
    throw Error(typeof detail === 'string' ? detail : '无法完成操作 · ' + response.status)
  }
  return response.json()
}
let timer
export function notify(message, error = false, action = null) {
  const box = $('notice')
  clearTimeout(timer)
  box.hidden = false
  box.classList.toggle('error', error)
  box.replaceChildren(icon(error ? 'CircleAlert' : 'CircleCheck'), el('span', '', message))
  box.onclick = null
  if (action) box.append(button(action[0], null, () => { box.hidden = true; action[1]() }))
  box.append(button('关闭消息', 'X', () => box.hidden = true, 'icon'))
  timer = setTimeout(() => box.hidden = true, action ? 30000 : error ? 10000 : 3400)
}
window.addEventListener('unhandledrejection', e => notify(e.reason?.message || '连接中断', true))

export function modal(title, kind = '') {
  const dialog = $('modal')
  if (dialog.open) dialog.close()
  dialog.className = kind
  $('modalTitle').textContent = title
  $('modalBody').replaceChildren()
  dialog.showModal()
  return $('modalBody')
}
$('closeModal').onclick = () => $('modal').close()
export function ask(title, value, submit, text = '') {
  const body = modal(title)
  const form = el('form', 'dialogForm')
  const input = el('input')
  input.type = 'text'
  input.value = value
  input.ariaLabel = title
  input.required = true
  input.maxLength = 200
  const confirm = button('确定', null, null, 'primary')
  if (text) form.append(el('p', '', text))
  form.append(input, confirm)
  form.onsubmit = async e => {
    e.preventDefault()
    if (!input.value.trim() || confirm.disabled) return
    confirm.disabled = true
    try {
      await submit(input.value.trim())
      $('modal').close()
    } catch (error) {
      let warning = form.querySelector('.warning')
      if (!warning) { warning = el('p', 'warning'); form.append(warning) }
      warning.textContent = error.message
    } finally { confirm.disabled = false }
  }
  body.append(form)
  input.select()
}
export function closeMenu() {
  $('menu').hidden = true
  $('menu').replaceChildren()
}
export function popup(x, y, items) {
  const menu = $('menu')
  menu.hidden = false
  menu.replaceChildren(...items)
  menu.style.left = Math.max(6, Math.min(x, innerWidth - menu.offsetWidth - 8)) + 'px'
  menu.style.top = Math.max(6, Math.min(y, innerHeight - menu.offsetHeight - 8)) + 'px'
}
export function choices(x, y, entries) {
  popup(x, y, entries.filter(Boolean).map(([text, glyph, action]) =>
    button(text, glyph, () => { closeMenu(); return action() })))
}
window.addEventListener('pointerdown', e => {
  if (!$('menu').contains(e.target)) closeMenu()
}, true)
export function kindIcon(type) {
  if (type === 'Preview3D') return 'Box'
  if (type.includes('Image')) return 'Image'
  if (type === 'PreviewAny') return 'FileText'
  if (type === 'branch') return 'GitBranch'
  if (type === 'start') return 'Play'
  if (['int', 'bool', 'float', 'string'].includes(type)) return 'Database'
  return 'Boxes'
}
export function pinColor(type) {
  if (type === 'IMAGE') return 'image'
  if (type === 'FILE_3D_GLB') return 'model'
  if (type === 'STRING' || type === '*') return 'text'
  if (type === 'EXEC') return 'exec'
  if (['INT', 'FLOAT', 'BOOLEAN', 'COMBO'].includes(type)) return 'number'
  return 'data'
}
export function download(url, name) {
  const a = el('a')
  a.href = url
  a.download = name
  a.click()
}
