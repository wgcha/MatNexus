/** 해석 프로그램에 플러그인을 붙이는 화면의 틀 — 받기 · 설치(ADR 0098 · 0099).
 *
 * 토큰은 셋이 함께 쓰므로 여기서 발급하지 않는다 — `PluginTokenPage` 한 곳이다(ADR 0109). */

import { type ReactNode, useState } from 'react'
import { Download } from 'lucide-react'
import { Link } from 'react-router-dom'

import { downloadFile } from '@/shared/api/client'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'

interface PluginSetupProps {
  /** 화면에 뜨는 프로그램 이름. */
  program: string
  description: string
  path: string
  file: string
  /** 받기 전에 볼 것 — 어느 판 · 어느 솔버인가. */
  support: string
  installTitle: string
  /** 설치 순서. `<li>` 들. */
  steps: ReactNode
  /** 토큰을 언제 묻는가. */
  tokenHint: string
}

export function PluginSetup({
  program,
  description,
  path,
  file,
  support,
  installTitle,
  steps,
  tokenHint,
}: PluginSetupProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (caught) {
      setError(caught instanceof Error ? caught : new Error('알 수 없는 오류'))
    } finally {
      setBusy(false)
    }
  }
  const download = () =>
    run(() =>
      downloadFile(`${path}?server=${encodeURIComponent(window.location.origin)}`, file)
    )

  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader
        title={`${program} 연결`}
        description={`${description} 아래 두 가지는 처음 한 번만 합니다.`}
      />
      <ErrorNotice error={error} />
      <Card>
        <CardHeader>
          <CardTitle>1. 플러그인 받기</CardTitle>
          <p className="text-muted-foreground">{support}</p>
          <p className="text-muted-foreground">
            v1.359.0 이하에서 받은 플러그인은 새로 받아야 토큰을 함께 씁니다.
          </p>
        </CardHeader>
        <CardContent>
          <Button disabled={busy} onClick={() => void download()}>
            <Download />
            플러그인 받기
          </Button>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>2. {installTitle}</CardTitle>
        </CardHeader>
        <CardContent>
          <ol className="list-decimal space-y-1 pl-5">
            {steps}
            <li>
              {tokenHint} 이 PC 의 다른 프로그램에 넣어 둔 토큰이 있으면 묻지 않습니다. 없으면{' '}
              <Link to="/easy/plugin-token" className="underline underline-offset-4">
                토큰 발급
              </Link>{' '}
              화면에서 받아 넣습니다.
            </li>
          </ol>
        </CardContent>
      </Card>
    </div>
  )
}
