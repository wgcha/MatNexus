/**
 * 데모판 빌드 — `npx vite build --config demo/vite.config.ts` (frontend 에서).
 *
 * 나오는 것은 `demo/dist/index.html` **하나**다. JS · CSS · 글꼴 · 녹화한 응답을 전부 품어서
 * 서버 없이 파일을 두 번 눌러도 열린다. 본판 빌드(`npm run build`)와는 서로 모른다.
 */
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import type { Plugin, Rolldown } from 'vite'

import pkg from '../package.json' with { type: 'json' }

const here = fileURLToPath(new URL('.', import.meta.url))
const src = path.resolve(here, '../src')

/** 주소창이 없는 곳(파일 · 틀 안)에서도 화면을 옮길 수 있게 길을 메모리에 둔다. */
const memoryRouter: Plugin = {
  name: 'demo-memory-router',
  enforce: 'pre',
  transform(code, id) {
    if (!id.endsWith('/routes/router.tsx')) return
    if (!code.includes('createBrowserRouter')) throw new Error('router.tsx 의 모양이 바뀌었습니다.')
    return { code: code.replaceAll('createBrowserRouter', 'createMemoryRouter'), map: null }
  },
}

const singleFile: Plugin = {
  name: 'demo-single-file',
  enforce: 'post',
  // Vite 가 자기 표식을 다 바꾼 **뒤**여야 한다 — 먼저 옮기면 `__VITE_PRELOAD__` 가 남는다.
  generateBundle: { order: 'post', handler: inline },
}

function inline(_: unknown, bundle: Rolldown.OutputBundle) {
  const html = bundle['index.html']
  if (html?.type !== 'asset') throw new Error('index.html 이 없습니다.')
  let page = String(html.source)
  for (const [name, one] of Object.entries(bundle)) {
    if (one === html) continue
    if (one.type === 'chunk') {
      const code = one.code
        .replaceAll('</script', '<\\/script')
        .replaceAll('<!--', '<\\!--')
        // 압축기가 남긴 제어문자 한 바이트 — 저장소의 글자 검사가 이 산출물도 본다.
        .replaceAll(String.fromCharCode(0x1f), '\\x1f')
      page = page
        .replace(/<script type="module"[^>]*src="[^"]*"[^>]*><\/script>/, '')
        .replace('</body>', () => `<script type="module">${code}</script>\n  </body>`)
    } else if (name.endsWith('.css')) {
      page = page.replace(/<link rel="stylesheet"[^>]*>/, () => `<style>${String(one.source)}</style>`)
    } else throw new Error(`한 파일에 못 넣은 것: ${name}`)
    delete bundle[name]
  }
  html.source = page
}

export default defineConfig({
  root: here,
  base: './',
  publicDir: false,
  plugins: [memoryRouter, react(), tailwindcss(), singleFile],
  define: { __APP_VERSION__: JSON.stringify(`v${pkg.version}`) },
  resolve: { alias: { '@': src, 'plotly.js-dist-min': path.resolve(here, 'plotlyStub.ts') } },
  assetsInclude: ['**/*.gz'],
  build: {
    outDir: path.resolve(here, 'dist'),
    emptyOutDir: true,
    assetsInlineLimit: () => true,
    cssCodeSplit: false,
    modulePreload: false,
    chunkSizeWarningLimit: 20_000,
    rolldownOptions: { output: { codeSplitting: false } },
  },
})
