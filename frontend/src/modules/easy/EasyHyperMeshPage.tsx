/** HyperMesh 연결 — 플러그인을 받고 토큰을 발급한다. 처음 한 번 하는 일이다(ADR 0098). */

import { useState } from 'react'
import { Download, KeyRound } from 'lucide-react'
import { Link } from 'react-router-dom'

import { downloadFile } from '@/shared/api/client'
import { tokensApi } from '@/shared/components/AccessTokens'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { SecretOnceDialog } from '@/shared/components/SecretOnceDialog'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'

/** 1년 — 해석 PC 에 붙어 있는 것이라 90일이면 매번 끊기고, 무기한이면 PC 를 바꿔도 남는다. */
const TOKEN_DAYS = 365

export default function EasyHyperMeshPage() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [token, setToken] = useState<string | null>(null)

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
      downloadFile(
        `/fitting/plugins/hypermesh?server=${encodeURIComponent(window.location.origin)}`,
        'MatNexus_HyperMesh.zip'
      )
    )
  const issue = () =>
    run(async () => setToken((await tokensApi.create('HyperMesh', true, TOKEN_DAYS)).token))

  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader
        title="HyperMesh 연결"
        description="HyperMesh 안에서 재료를 찾아 모델에 바로 등록합니다. 아래 세 가지는 처음 한 번만 합니다."
      />
      <ErrorNotice error={error} />
      <Card>
        <CardHeader>
          <CardTitle>1. 플러그인 받기</CardTitle>
          <p className="text-muted-foreground">
            HyperMesh 2024 이상. Radioss 와 OptiStruct 모델에 등록합니다. 시험판입니다.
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
          <CardTitle>2. HyperMesh 에 추가</CardTitle>
        </CardHeader>
        <CardContent>
          <ol className="list-decimal space-y-1 pl-5">
            <li>받은 파일의 압축을 풀어 지우지 않을 폴더에 둡니다.</li>
            <li>
              HyperMesh 에서 <strong>File › Extensions › Add Extension</strong> 을 누르고 압축을 푼{' '}
              <strong>MatNexus</strong> 폴더를 고릅니다.
            </li>
            <li>목록에서 MatNexus 의 스위치를 켭니다.</li>
          </ol>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>3. 토큰 넣기</CardTitle>
          <p className="text-muted-foreground">
            리본의 MatNexus › Materials 를 처음 누르면 토큰을 묻습니다. 읽기 전용이고 1년 뒤
            만료됩니다.
          </p>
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
        title="HyperMesh 토큰이 발급되었습니다"
        description="복사해서 HyperMesh 의 MatNexus 설정 창에 붙여 넣으세요."
        secret={token ?? ''}
        footnote="이 값은 다시 표시되지 않습니다. 잃어버리면 폐기하고 새로 발급하세요."
        confirmLabel="복사했습니다"
      />
    </div>
  )
}
