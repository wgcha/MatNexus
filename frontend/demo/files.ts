/**
 * 파일 받기 — 앱은 `<a download>` 를 눌러 저장한다. 링크로 연 데모는 남의 틀(iframe) 안이라
 * 브라우저가 그것을 막고, 막혔다는 말도 없다. 그래서 받을 파일을 붙잡아 **내용을 보여 준다.**
 */

export interface CaughtFile {
  name: string
  text: string
}

type Listener = (file: CaughtFile) => void
let listener: Listener | null = null
export const onFile = (next: Listener | null) => {
  listener = next
}

/** 파일로 연 데모(틀 밖)에서는 브라우저가 직접 저장할 수 있다. */
export const framed = window.self !== window.top

export function catchDownloads(): void {
  const blobs = new Map<string, Blob>()
  const make = URL.createObjectURL.bind(URL)
  URL.createObjectURL = (source: Blob | MediaSource) => {
    const url = make(source)
    if (source instanceof Blob) blobs.set(url, source)
    return url
  }
  const release = URL.revokeObjectURL.bind(URL)
  URL.revokeObjectURL = (url: string) => {
    blobs.delete(url)
    release(url)
  }
  const click = HTMLAnchorElement.prototype.click
  HTMLAnchorElement.prototype.click = function (this: HTMLAnchorElement) {
    const blob = this.download ? blobs.get(this.href) : undefined
    if (!blob) return click.call(this)
    if (!framed) click.call(this)
    const name = this.download
    void blob.text().then((text) => listener?.({ name, text }))
  }
}

interface Saver {
  save: (request: { filename: string; data: string }) => Promise<unknown>
}

/** 링크로 연 데모가 파일을 저장하는 길. 없는 곳(일부 앱)에서는 `null` 이다. */
export async function saver(): Promise<Saver | null> {
  const host = (window as { claude?: { use?: (name: string) => Promise<unknown> } }).claude
  try {
    return ((await host?.use?.('downloads')) as Saver | null) ?? null
  } catch {
    return null
  }
}
