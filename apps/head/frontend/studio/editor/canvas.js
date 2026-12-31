// Adapted from The seed · Open AGI bfbb7db, MIT. See apps/openagi/LICENSE-OpenAGI.
// flow-canvas.js and editor.js. Keep the pin cache in world coordinates.
const $ = id => document.getElementById(id)
const SVG_NS = 'http://www.w3.org/2000/svg'
const ED_ZOOM_MIN = 0.055, ED_ZOOM_MAX = 2.6
const edCanvasEl = () => $('bpCanvas')
let bp, bpPan = { x: 40, y: 50 }, bpZoom = 1, bpRunLinkId = null
let edSyncZoom, pinTypeOf

export function useCanvas(flow, sync, typeOf) {
  bp = flow
  edSyncZoom = sync
  pinTypeOf = typeOf
  pinWorldReset()
}
export function highlightLink(id) {
  bpRunLinkId = id
  renderLinks()
}
export function setView(x, y, zoom) {
  bpPan = { x, y }
  bpZoom = Math.min(ED_ZOOM_MAX, Math.max(ED_ZOOM_MIN, zoom))
  applyBpTransform()
}
export { bpPan, bpZoom, nodeById, pinWorldReset, portPos, renderLinks, fitView,
         screenToWorld, linkD, edZoomAt, applyBpTransform }

function applyBpTransform(){
  $('bpWorld').style.transform = `translate(${bpPan.x}px, ${bpPan.y}px) scale(${bpZoom})`;
  if(typeof edSyncZoom === 'function') edSyncZoom();
}
function fitView(){
  if(!bp || (!bp.nodes.length && !(bp.frames || []).length)){
    bpPan = { x: 40, y: 50 }; bpZoom = 1;
    applyBpTransform();
    return;
  }
  const cw = $('bpCanvas').clientWidth, ch = $('bpCanvas').clientHeight;
  // 适应视图要同时框住节点和注释面板，否则刚框出来的注释会被挤到屏幕外。
  // 节点按真实 DOM 尺寸量：固定 230×160 会漏掉多参数 / 多引脚的高节点
  // （实测可到 340px+），适应视图后它的底部引脚被推到视口外，拖不了线
  const boxes = bp.nodes.map(n => {
    const el = $('n-' + n.id);
    return {
      x: n.x, y: n.y,
      w: el ? Math.max(230, el.offsetWidth + 24) : 230,
      h: el ? Math.max(160, el.offsetHeight + 24) : 160,
    };
  })
    .concat((bp.frames || []).map(f => ({ x:f.x, y:f.y, w:f.w, h:f.h })));
  const minX = Math.min(...boxes.map(b => b.x));
  const minY = Math.min(...boxes.map(b => b.y));
  const w = Math.max(...boxes.map(b => b.x + b.w)) - minX;
  const h = Math.max(...boxes.map(b => b.y + b.h)) - minY;
  bpZoom = Math.max(ED_ZOOM_MIN, Math.min(1.1, Math.min((cw - 100) / w, (ch - 130) / h)));
  bpPan.x = (cw - w * bpZoom) / 2 - minX * bpZoom;
  bpPan.y = (ch - h * bpZoom) / 2 - minY * bpZoom;
  applyBpTransform();
  renderLinks();
}

function screenToWorld(cx, cy){
  const r = $('bpCanvas').getBoundingClientRect();
  return { x: (cx - r.left - bpPan.x) / bpZoom, y: (cy - r.top - bpPan.y) / bpZoom };
}
/* 引脚位置缓存：量一次，记下「量的时候节点在哪」，之后全靠加法。
   为什么必须缓存：`getBoundingClientRect()` 会强制同步布局，而拖拽时我们每帧都在写
   `transform`/`d`，一写一读就是一次完整重排（78 条线 = 156 次读）。UE 的 SGraphPanel
   从来不这么干——引脚屏幕坐标是节点位置 + 缓存的本地偏移，纯算术，因此拖动时一次布局都不用。
   世界坐标与 bpPan/bpZoom 无关（公式里约掉了），所以缩放平移都不会让缓存失效；
   只有「节点自身尺寸/结构变了」才失效，那是 renderNodes() 的事。 */
const pinWorld = new Map();      // 'nodeId|dir|key' -> { x, y, nx, ny }
function pinWorldReset(){ pinWorld.clear(); }

function portPos(nodeId, dir, key){
  const n = nodeById(nodeId);
  if(!n) return null;
  const k = nodeId + '|' + dir + '|' + key;
  const c = pinWorld.get(k);
  if(c) return { x: c.x + (n.x - c.nx), y: c.y + (n.y - c.ny) };   // 热路径：0 次 DOM 读
  const el = $('n-' + nodeId);
  const pin = el && el.querySelector(`.pin[data-dir="${dir}"][data-key="${CSS.escape(key)}"]`);
  if(!pin) return null;
  const r = pin.getBoundingClientRect();
  const cv = $('bpCanvas').getBoundingClientRect();
  const x = (r.left + r.width / 2 - cv.left - bpPan.x) / bpZoom;
  const y = (r.top + r.height / 2 - cv.top - bpPan.y) / bpZoom;
  pinWorld.set(k, { x, y, nx: n.x, ny: n.y });
  return { x, y };
}
function linkD(a, b){
  const dx = Math.max(42, Math.abs(b.x - a.x) * .5);
  return `M${a.x},${a.y} C${a.x + dx},${a.y} ${b.x - dx},${b.y} ${b.x},${b.y}`;
}

function nodeById(id){
  return bp ? bp.nodes.find(n => n.id === id) : null;
}
function pinType(n, key){
  const t = (typeof pinTypeOf === 'function') ? pinTypeOf(n, key, bp ? bp.vars : null) : null;
  return t || 'string';
}

/* 连线渲染：**增量更新**。
 * 旧版每次把全部 path 删掉重建（78 条 = 78 次 createElement + 78 个闭包），
 * 而且「量一条 → 建一条 → 插一条」交替进行，每插一次 DOM 就废掉一次布局缓存，
 * 78 条连线就是 78 次强制重排——拖节点时每帧都这么走，必卡。
 * 现在：元素按 link.id 复用；先批量量完（量的时候不写 DOM，只触发一次布局），再统一写属性。 */
const bpLinkEls = new Map();      // link.id → <path>

/* movedNodes 传节点 id 的 Set 时只更新「两端沾到这些节点」的连线（拖拽时的热路径） */
function renderLinks(movedNodes){
  if(!bp) return;
  const svg = $('bpLinks');
  if(!svg) return;
  const only = (movedNodes instanceof Set && movedNodes.size) ? movedNodes : null;
  const keep = new Set();
  const jobs = [];

  // 引脚坐标走缓存（冷启动才量，热路径纯算术）：拖拽时这里一次布局都不触发
  for(const l of bp.links){
    keep.add(l.id);
    const el = bpLinkEls.get(l.id);
    if(only && el && el.isConnected && !only.has(l.from.node) && !only.has(l.to.node)) continue;
    const a = portPos(l.from.node, 'out', l.from.key);
    const b = portPos(l.to.node, 'in', l.to.key);
    if(!a || !b){
      if(el){ el.remove(); bpLinkEls.delete(l.id); }
      continue;
    }
    jobs.push({ l, el, a, b });
  }

  let frag = null;
  for(const j of jobs){
    const a = j.a, b = j.b;
    let el = j.el;
    if(!el || !el.isConnected){
      el = document.createElementNS(SVG_NS, 'path');
      el.dataset.link = j.l.id;          // 点击删除走事件委托，不再逐条绑监听
      bpLinkEls.set(j.l.id, el);
      (frag || (frag = document.createDocumentFragment())).appendChild(el);
    }
    const pt = pinType(nodeById(j.l.from.node), j.l.from.key);
    const cls = 'bp-link t-' + pt + (j.l.id === bpRunLinkId ? ' active' : '');
    if(el.getAttribute('class') !== cls) el.setAttribute('class', cls);
    el.setAttribute('d', linkD(a, b));
  }
  if(frag) svg.appendChild(frag);

  // 已经不在 bp.links 里的连线，元素一并清掉
  bpLinkEls.forEach((el, id) => { if(!keep.has(id)){ el.remove(); bpLinkEls.delete(id); } });
}

function edZoomAt(factor, clientX, clientY){
  const c = edCanvasEl();
  if(!c) return;
  const r = c.getBoundingClientRect();
  const mx = clientX - r.left, my = clientY - r.top;
  const wx = (mx - bpPan.x) / bpZoom, wy = (my - bpPan.y) / bpZoom;
  const next = Math.min(ED_ZOOM_MAX, Math.max(ED_ZOOM_MIN, bpZoom * factor));
  if(Math.abs(next - bpZoom) < .0005) return;
  bpZoom = next;
  bpPan.x = mx - wx * bpZoom;
  bpPan.y = my - wy * bpZoom;
  applyBpTransform();
}
