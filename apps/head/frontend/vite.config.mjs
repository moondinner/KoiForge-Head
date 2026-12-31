import {defineConfig} from 'vite'
import {fileURLToPath} from 'node:url'
const entry = name => fileURLToPath(new URL(name, import.meta.url))
export default defineConfig({
  plugins: [{
    name: 'head-package-list',
    generateBundle(_, bundle) {
      const packages = new Set()
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue
        for (const id of Object.keys(chunk.modules)) {
          const path = id.replaceAll('\\', '/')
          if (!path.includes('/node_modules/')) continue
          const name = path.split('/node_modules/').pop().split('/')
          packages.add(name.slice(0, name[0].startsWith('@') ? 2 : 1).join('/'))
        }
      }
      this.emitFile({type:'asset', fileName:'packages.json', source:JSON.stringify([...packages].sort())})
    },
  }],
  resolve: {dedupe: ['three', 'lucide', 'react', 'react-dom', 'lucide-react']},
  build: {
    rollupOptions: {input: {head: entry('index.html'), studio: entry('studio/index.html')}},
  },
})
