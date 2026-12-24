/**
 * 데모판의 시작 — 가짜 서버를 세운 **뒤에** 앱을 부른다. 화면 코드는 본판 그대로다.
 */

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import './demo.css'
import recordedUrl from './recorded.json.gz?inline'
import { DemoBar } from './DemoBar'
import { createServer } from './fakeServer'
import type { Recorded } from './fakeServer'
import { catchDownloads } from './files'

async function unpack(dataUrl: string): Promise<Recorded> {
  const packed = Uint8Array.from(atob(dataUrl.slice(dataUrl.indexOf(',') + 1)), (one) =>
    one.charCodeAt(0)
  )
  const stream = new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'))
  return (await new Response(stream).json()) as Recorded
}

/** 틀 안에서는 저장소를 읽기만 해도 터진다. 그때는 이 화면을 여는 동안만 기억한다. */
for (const name of ['localStorage', 'sessionStorage'] as const) {
  try {
    void window[name].length
  } catch {
    const kept = new Map<string, string>()
    const store: Storage = {
      get length() {
        return kept.size
      },
      clear: () => kept.clear(),
      getItem: (key) => kept.get(key) ?? null,
      key: (index) => [...kept.keys()][index] ?? null,
      removeItem: (key) => void kept.delete(key),
      setItem: (key, value) => void kept.set(key, String(value)),
    }
    Object.defineProperty(window, name, { value: store })
  }
}

const container = document.getElementById('root')
if (!container) throw new Error('#root 를 찾을 수 없습니다')

const answer = createServer(await unpack(recordedUrl))
const outside = window.fetch.bind(window)
window.fetch = async (input, init) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
  // blob: · data: 는 브라우저 안의 것이다. 그 밖의 주소는 데모에서 쓰지 않는다.
  if (/^(blob|data):/.test(url)) return outside(input, init)
  if (!url.startsWith('/api/')) throw new TypeError('데모판은 네트워크를 쓰지 않습니다.')
  const body = typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : undefined
  return answer(init?.method ?? 'GET', url.slice('/api'.length), body)
}
catchDownloads()

// 틀 안에서는 폼 제출이 막혀 「찾기」 가 조용히 안 먹는다. 제출 이벤트만 직접 보낸다 — 본판
// 화면은 어차피 그 이벤트를 받아 스스로 처리한다(Enter 도 단추 클릭으로 온다).
document.addEventListener('click', (event) => {
  const button = event.target instanceof Element && event.target.closest('button, input')
  if (event.defaultPrevented || !button) return
  const { form, type } = button as HTMLButtonElement | HTMLInputElement
  if (!form || type !== 'submit') return
  event.preventDefault()
  if (form.noValidate || form.reportValidity())
    form.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }))
})

const { default: App } = await import('@/App')
createRoot(container).render(
  <StrictMode>
    <App />
    <DemoBar />
  </StrictMode>
)
