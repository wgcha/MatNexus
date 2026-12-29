/** 데모 표시와, 받은 파일의 내용을 보여 주는 창. */

import { useEffect, useState } from 'react'
import { Copy, Download, X } from 'lucide-react'

import { Button } from '@/shared/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/shared/components/ui/dialog'
import { copyText } from '@/shared/lib/clipboard'
import { framed, onFile, saver } from './files'
import type { CaughtFile } from './files'

export function DemoBar() {
  const [file, setFile] = useState<CaughtFile | null>(null)
  const [save, setSave] = useState<Awaited<ReturnType<typeof saver>>>(null)
  const [shown, setShown] = useState(true)
  const [said, setSaid] = useState('')

  useEffect(() => {
    onFile((next) => {
      setSaid('')
      setFile(next)
    })
    if (framed) void saver().then((found) => setSave(() => found))
    // 아래쪽 단추를 가리지 않게 잠시 뒤 물러난다.
    const timer = setTimeout(() => setShown(false), 8000)
    return () => {
      clearTimeout(timer)
      onFile(null)
    }
  }, [])

  const keep = async () => {
    if (!file || !save) return
    try {
      // 솔버 확장자(.k · .inp …)는 이 길이 안 받는다 — .txt 를 덧붙인다.
      await save.save({ filename: `${file.name}.txt`, data: file.text })
      setSaid('저장했습니다.')
    } catch (error) {
      const declined = (error as { code?: string } | null)?.code === 'declined'
      setSaid(declined ? '저장을 취소했습니다.' : '여기서는 저장할 수 없습니다 — 복사해 쓰세요.')
    }
  }

  return (
    <>
      {shown && (
        <p className="bg-foreground text-background fixed bottom-2 left-1/2 z-40 flex -translate-x-1/2 items-center gap-2 rounded-full py-1 pr-1 pl-3 text-xs whitespace-nowrap">
          데모판 · 예시 데이터 · 서버와 연결 안 됨
          <button type="button" aria-label="데모 표시 닫기" className="p-1" onClick={() => setShown(false)}>
            <X className="size-4" />
          </button>
        </p>
      )}
      <Dialog open={file !== null} onOpenChange={(open) => !open && setFile(null)}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle className="break-all">{file?.name}</DialogTitle>
            <DialogDescription>
              {framed
                ? '본판에서는 이 파일이 바로 저장됩니다. 데모에서는 내용을 보여 줍니다.'
                : '브라우저가 이 파일을 저장했습니다. 내용은 아래와 같습니다.'}
            </DialogDescription>
          </DialogHeader>
          <pre className="bg-muted max-h-[55vh] overflow-auto rounded-md p-3 font-mono text-xs">
            {file?.text}
          </pre>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              onClick={async () =>
                setSaid((await copyText(file?.text ?? '')) ? '복사했습니다.' : '복사하지 못했습니다.')
              }
            >
              <Copy />
              내용 복사
            </Button>
            {save && (
              <Button variant="outline" onClick={() => void keep()}>
                <Download />
                .txt 로 저장
              </Button>
            )}
            <span role="status">{said}</span>
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}
