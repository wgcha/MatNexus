/** 2단계 — 무슨 해석에 쓰나. **모델 이름(MAT_024 …)을 몰라도 고를 수 있어야 한다.** */

import { useState } from 'react'

import { stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, Purpose, State } from '@/modules/easy/api'
import type { Flow } from '@/modules/easy/flow'
import { StateBadge, StateMark } from '@/modules/easy/parts'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'

/** 여러 재료의 상태를 센다. 안 온 재료는 세지 않는다. */
export function Tally({
  rows,
  purpose,
  solver,
}: {
  rows: MaterialPurposes[]
  purpose: string
  solver?: string
}) {
  const count: Record<State, number> = { ready: 0, basic: 0, data: 0, none: 0 }
  for (const row of rows) count[(stateFor(row, purpose, solver)?.state ?? 'none') as State] += 1
  return (
    <div className="space-y-1.5">
      <div className="bg-muted flex h-1.5 overflow-hidden rounded-full">
        <div className="bg-emerald-500" style={{ width: `${(count.ready / rows.length) * 100}%` }} />
        <div className="bg-amber-400" style={{ width: `${(count.basic / rows.length) * 100}%` }} />
      </div>
      <p className="flex flex-wrap gap-x-3 text-sm">
        {(Object.keys(count) as State[]).map((state) => (
          <span key={state}>
            <StateMark state={state} /> {count[state]}
          </span>
        ))}
        <span className="text-muted-foreground">/ {rows.length}종</span>
      </p>
    </div>
  )
}

/** 1종이면 배지, 여러 종이면 세어서. */
export function Readiness(props: { rows: MaterialPurposes[]; purpose: string; solver?: string }) {
  if (props.rows.length === 0) return null
  if (props.rows.length === 1)
    return (
      <StateBadge
        state={(stateFor(props.rows[0], props.purpose, props.solver)?.state ?? 'none') as State}
      />
    )
  return <Tally {...props} />
}

/** 「잘 모르겠어요」 — 해석 용어 대신 일어나는 일로 묻는다. 답은 목적 표의 key 다. */
const QUESTIONS: { label: string; to?: string; then?: { label: string; to: string }[] }[] = [
  {
    label: '힘을 받을 때 버티는지',
    then: [
      { label: '천천히 누르거나 당김', to: 'static' },
      { label: '떨어지거나 부딪힘', to: 'drop' },
      { label: '오랫동안 되풀이해서 걸림', to: 'fatigue' },
    ],
  },
  { label: '흔들림이나 소리', to: 'vibration' },
  { label: '온도 · 습도, 오래 두었을 때의 변형', to: 'thermal' },
  { label: '찍어 내거나 사출로 만드는 과정', to: 'forming' },
]

function Helper({ keys, onPick }: { keys: string[]; onPick: (key: string) => void }) {
  const [asked, setAsked] = useState<{ label: string; to: string }[] | null>(null)
  const options = asked ?? QUESTIONS
  return (
    <CardContent className="space-y-2">
      <p className="text-sm font-medium">
        {asked ? '힘이 어떻게 걸리나요?' : '무엇이 궁금한가요?'}
      </p>
      <div className="flex flex-wrap gap-2">
        {options
          .filter((one) => !one.to || keys.includes(one.to))
          .map((one) => (
            <Button
              key={one.label}
              variant="outline"
              onClick={() => (one.to ? onPick(one.to) : 'then' in one && setAsked(one.then ?? null))}
            >
              {one.label}
            </Button>
          ))}
        {asked && (
          <Button variant="ghost" onClick={() => setAsked(null)}>
            처음으로
          </Button>
        )}
      </div>
    </CardContent>
  )
}

export function PurposeStep({
  flow,
  purposes,
  rows,
  go,
}: {
  flow: Flow
  purposes: Purpose[]
  rows: MaterialPurposes[]
  go: (change: Partial<Flow>) => void
}) {
  const [helping, setHelping] = useState(false)
  const pick = (purpose: string) => {
    // 목적이 바뀌면 솔버도 다시 고른다 — 그 목적에 없는 솔버일 수 있다.
    go({ purpose, solver: purpose === flow.purpose ? flow.solver : '', step: 'data' })
  }
  return (
    <>
      <h2 className="mb-3 font-medium">어떤 해석에 쓰나요?</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {purposes.map((one) => (
          <button key={one.key} type="button" className="group text-left" onClick={() => pick(one.key)}>
            <Card className="group-hover:ring-foreground/40 h-full">
              <CardHeader>
                <CardTitle>{one.label}</CardTitle>
                <p className="text-muted-foreground">{one.hint}</p>
              </CardHeader>
              <CardContent className="mt-auto space-y-2">
                <p className="text-muted-foreground text-xs">{one.models}</p>
                <Readiness rows={rows} purpose={one.key} />
              </CardContent>
            </Card>
          </button>
        ))}
        <Card className={helping ? 'sm:col-span-2 xl:col-span-3' : undefined}>
          <CardHeader>
            <CardTitle>잘 모르겠어요</CardTitle>
            <p className="text-muted-foreground">질문 두 개로 골라 드립니다</p>
          </CardHeader>
          {helping ? (
            <Helper keys={purposes.map((one) => one.key)} onPick={pick} />
          ) : (
            <CardContent className="mt-auto">
              <Button variant="outline" onClick={() => setHelping(true)}>
                질문으로 고르기
              </Button>
            </CardContent>
          )}
        </Card>
      </div>
    </>
  )
}
