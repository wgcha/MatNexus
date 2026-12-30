/** 해석 프로그램에 플러그인을 붙이는 화면의 틀 — 받기 · 설치 · 토큰(ADR 0098 · 0099 · 0109). */

import { type ReactNode, useState } from 'react'
import { Download, KeyRound } from 'lucide-react'
import { Link } from 'react-router-dom'

import { downloadFile } from '@/shared/api/client'
import { tokensApi } from '@/shared/components/AccessTokens'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { SecretOnceDialog } from '@/shared/components/SecretOnceDialog'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import { useResource } from '@/shared/hooks/useResource'
import { stamp } from '@/shared/lib/datetime'

/** 1년 — 해석 PC 에 붙어 있는 것이라 90일이면 매번 끊기고, 무기한이면 PC 를 바꿔도 남는다. */
const TOKEN_DAYS = 365

/** 플러그인들이 토큰 하나를 함께 쓴다(ADR 0109). */
const TOKEN_NAME = 'CAE 플러그인'

/** 함께 쓰기 전에는 프로그램 이름으로 발급했다. 읽기 전용이라고 다 세면 포털이 받아 간 것까지 잡힌다. */
const TOKEN_NAMES = [TOKEN_NAME, 'HyperMesh', 'Ansys', 'Abaqus']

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
  const [token, setToken] = useState<string | null>(null)
  // 못 읽어도 발급은 된다 — 안내 한 줄이 빠질 뿐이라 오류를 띄우지 않는다.
  const tokens = useResource(() => tokensApi.list(), [])
  const usable = (tokens.data ?? []).find(
    (one) =>
      TOKEN_NAMES.includes(one.name) &&
      one.read_only &&
      !one.revoked_at &&
      (!one.expires_at || new Date(one.expires_at) > new Date())
  )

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
  const issue = () =>
    run(async () => {
      setToken((await tokensApi.create(TOKEN_NAME, true, TOKEN_DAYS)).token)
      tokens.reload()
    })

  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader
        title={`${program} 연결`}
        description={`${description} 아래 세 가지는 처음 한 번만 합니다.`}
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
          <ol className="list-decimal space-y-1 pl-5">{steps}</ol>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>3. 토큰 넣기</CardTitle>
          <p className="text-muted-foreground">
            {tokenHint} 토큰 하나를 HyperMesh · Ansys · Abaqus 가 함께 씁니다. 이 PC 의 다른
            프로그램에 이미 넣었다면 건너뛰세요.
          </p>
          {usable && (
            <p className="text-muted-foreground">
              쓸 수 있는 토큰이 있습니다: {usable.name}
              {usable.expires_at && ` (만료 ${stamp(usable.expires_at)})`}. 다른 PC 이거나 토큰을 새로 넣어야
              할 때만 발급하세요.
            </p>
          )}
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          <Button variant="outline" disabled={busy} onClick={() => void issue()}>
            <KeyRound />
            토큰 발급
          </Button>
          <Link to="/me" className="text-muted-foreground text-sm hover:underline">
            발급한 토큰 보기 · 폐기
          </Link>
        </CardContent>
      </Card>
      <SecretOnceDialog
        open={token !== null}
        onClose={() => setToken(null)}
        title="CAE 플러그인 토큰이 발급되었습니다"
        description={`복사해서 ${program} 의 MatNexus 설정 창에 붙여 넣으세요. 이 PC 의 다른 프로그램에는 다시 넣지 않아도 됩니다. 읽기 전용이고 1년 뒤 만료됩니다.`}
        secret={token ?? ''}
        footnote="이 값은 다시 표시되지 않습니다. 잃어버리면 폐기하고 새로 발급하세요."
        confirmLabel="복사했습니다"
      />
    </div>
  )
}
