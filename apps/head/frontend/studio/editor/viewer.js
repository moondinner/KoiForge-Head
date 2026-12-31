// Loaded only when a model is opened. A closed preview owns no WebGL context or animation loop.
import * as THREE from 'three'
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {createElement, Focus, Network} from 'lucide'

// Keep the renderer independent of the editor's page-level handlers.
function el(tag, cls, text = '') {
  const element = document.createElement(tag)
  element.className = cls
  element.textContent = text
  return element
}
function button(label, icon, action, cls) {
  const element = el('button', cls)
  element.title = label
  element.append(createElement(icon === 'Focus' ? Focus : Network, {width:16,height:16}),el('span','',label))
  element.onclick = action
  return element
}

export async function showModel(body, url, dialog) {
  const stage = el('div','modelStage')
  const loading = el('p','', '正在读取 GLB…')
  body.append(stage)
  stage.append(loading)
  const renderer = new THREE.WebGLRenderer({antialias:true, alpha:true})
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  stage.append(renderer.domElement)
  const scene = new THREE.Scene()
  const light = new THREE.DirectionalLight(0xfff8ec,2.2)
  light.position.set(4,7,5)
  const rim = new THREE.DirectionalLight(0xc7eaff,1.5)
  rim.position.set(-5,2,-3)
  scene.add(light,rim,new THREE.HemisphereLight(0xffffff,0xc7d7ea,2.25))
  const camera = new THREE.PerspectiveCamera(36,1,.001,1000)
  const controls = new OrbitControls(camera,renderer.domElement)
  const draw = () => renderer.render(scene,camera)
  const resize = new ResizeObserver(() => {
    if (!stage.clientWidth || !stage.clientHeight) return
    camera.aspect = stage.clientWidth / stage.clientHeight
    camera.updateProjectionMatrix()
    renderer.setSize(stage.clientWidth, stage.clientHeight)
    draw()
  })
  resize.observe(stage)
  controls.addEventListener('change',draw)
  let disposed = false
  function dispose(model) {
    model.traverse(o => {
      o.geometry?.dispose()
      for (const m of [o.material].flat().filter(Boolean)) {
        for (const v of Object.values(m)) if (v?.isTexture) {
          v.source.data?.close?.()
          v.dispose()
        }
        m.dispose()
      }
    })
  }
  dialog.addEventListener('close', () => {
    disposed = true
    resize.disconnect()
    controls.dispose()
    dispose(scene)
    renderer.dispose()
    renderer.forceContextLoss()
  }, {once:true})
  const loadingManager = new THREE.LoadingManager()
  loadingManager.setURLModifier(resource => {
    if (resource === url || /^(blob:|data:)/.test(resource)) return resource
    throw Error('请使用嵌入贴图的本地 GLB 文件')
  })
  const glb = await new GLTFLoader(loadingManager).loadAsync(url)
  if (disposed) { dispose(glb.scene); return }
  scene.add(glb.scene)
  const bounds = new THREE.Box3().setFromObject(glb.scene)
  const {center, radius} = bounds.getBoundingSphere(new THREE.Sphere())
  if (bounds.isEmpty() || !radius) throw Error('模型没有可见网格')
  const distance = radius * 3.45
  camera.near = radius / 500
  camera.far = radius * 100
  camera.updateProjectionMatrix()
  controls.target.copy(center)
  controls.minDistance = radius * .03
  controls.maxDistance = radius * 25
  function reset() {
    camera.position.copy(center).add(new THREE.Vector3(0,.15,distance))
    controls.target.copy(center)
    controls.update()
    draw()
  }
  reset()
  loading.remove()
  let wire = false
  stage.append(button('回正', 'Focus',reset,'recenter'),button('线框','Network',() => {
    wire = !wire
    glb.scene.traverse(o => {
      for (const m of [o.material].flat().filter(Boolean)) m.wireframe = wire
    })
    draw()
  },'wire'))
  return {
    scene: glb.scene, draw, reset,
    focusFeet() {
      const target = new THREE.Vector3(center.x,bounds.min.y+.06,center.z)
      const custom = glb.scene.getObjectByName('CustomFootwear')
      const offset = new THREE.Vector3(.18,.15,.38)
      if (custom) {
        new THREE.Box3().setFromObject(custom).getCenter(target)
        offset.multiplyScalar(1.32 / Math.min(1,camera.aspect))
      }
      camera.position.copy(target).add(offset)
      controls.target.copy(target)
      controls.update()
      draw()
    }
  }
}
