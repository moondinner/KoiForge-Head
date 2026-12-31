import './editor/studio.js'

const params = new URLSearchParams(location.search)
const role = params.get('pilot')
const look = params.get('look')
if (role) {
  const back = new URLSearchParams({role})
  if (look) back.set('look',look)
  const part = params.get('part')
  if (['00','01','02'].includes(part)) back.set('part', part)
  document.querySelector('.brand').href = '/?' + back
}
