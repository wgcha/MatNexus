/** 4단계 — 어느 솔버로 푸나. 그 목적에 카드 형식이 있는 솔버만 선다. */

import { Link } from 'react-router-dom'

import type { MaterialPurposes, Purpose } from '@/modules/easy/api'
import { requestHref } from '@/modules/easy/flow'
import type { Flow } from '@/modules/easy/flow'
import { Readiness } from '@/modules/easy/PurposeStep'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'

export function SolverStep({
  flow,
  purpose,
  rows,
  go,
}: {
  flow: Flow
  purpose: Purpose
  rows: MaterialPurposes[]
  go: (change: Partial<Flow>) => void
}) {
  return (
    <>
      <h2 className="mb-3 font-medium">어느 솔버로 푸나요?</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {purpose.solvers.map((one) => (
          <button
            key={one.key}
            type="button"
            className="group text-left"
            onClick={() => go({ solver: one.key, step: 'card' })}
          >
            <Card className="group-hover:ring-foreground/40 h-full">
              <CardHeader>
                <CardTitle>{one.label}</CardTitle>
              </CardHeader>
              <CardContent className="mt-auto">
                <Readiness rows={rows} purpose={purpose.key} solver={one.key} />
              </CardContent>
            </Card>
          </button>
        ))}
        {purpose.unsupported.map((label) => (
          <Card key={label} className="bg-muted/40">
            <CardHeader>
              <CardTitle>{label}</CardTitle>
              <p className="text-muted-foreground">아직 파일로 내지 못합니다</p>
            </CardHeader>
            <CardContent className="mt-auto">
              <Button variant="outline" size="sm" asChild>
                <Link to={requestHref({ ...flow, purpose: purpose.key, solver: label })}>
                  물성 요청
                </Link>
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
      <p className="text-muted-foreground mt-3 text-sm">
        이 목적의 물성모델: {purpose.models}.
        {purpose.basic_note && ` 「기본 카드만」 은 ${purpose.basic_note}.`}
      </p>
    </>
  )
}
