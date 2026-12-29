/**
 * 3단계 — 어느 시험데이터로 만든 카드를 쓰나(ADR 0103).
 *
 * **기본은 서버가 권한다**: 확정된 카드가 있으면 그것, 없으면 가장 최근 시험일의 평균. 다른
 * 시험을 고르면 「다음」 에서 초안 카드가 만들어지고 그 번호가 주소에 남는다.
 *
 * **채택 전 시험**은 서버가 기본 처리를 돌려 보고 만든다(ADR 0105). 담당자가 볼 것이 나오면 카드
 * 대신 까닭이 오고, 그것을 적은 요청서로 넘긴다.
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'

import { easyApi, stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, Purpose, TestData, TestDataPick } from '@/modules/easy/api'
import { requestHref } from '@/modules/easy/flow'
import type { Flow } from '@/modules/easy/flow'
import { SELECT_CLASS, Segmented, plain } from '@/modules/easy/parts'
import { STATUS_LABELS } from '@/modules/fitting/api'
import { ApiError } from '@/shared/api/client'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Badge } from '@/shared/components/ui/badge'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/shared/components/ui/dialog'
import { Label } from '@/shared/components/ui/label'
import { Skeleton } from '@/shared/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'

type Stat = NonNullable<TestDataPick['stat']>
type Go = (change: Partial<Flow>, replace?: boolean) => void

/** 원천에서 무엇을 골랐나. */
interface Choice {
  source: number
  branch: number
  runs: string[]
  stat: Stat
}

/** 채택한 시험이 먼저다 — 채택 전 시험은 채택한 것이 하나도 없을 때만 저절로 골라진다. */
function choose(data: TestData, source: number, branch: number, bundle?: number): Choice {
  const bundles = data.sources[source].branches[branch]?.bundles ?? []
  const looked = bundles.findIndex((one) => one.runs.some((run) => run.adopted))
  const runs = bundles[bundle ?? Math.max(looked, 0)]?.runs ?? []
  const adopted = runs.filter((one) => one.adopted)
  const picked = adopted.length > 0 ? adopted : runs
  return { source, branch, runs: picked.map((one) => one.id), stat: 'mean' }
}

/** 서버가 권하는 선택 — 인장, 가장 최근 시험일, 평균. */
function defaultChoice(data: TestData): Choice | null {
  if (!data.default) return null
  const at = data.sources.findIndex((one) => one.key === data.default!.source)
  return at < 0 ? null : choose(data, at, data.default.branch, data.default.bundle)
}

function pickOf(data: TestData, choice: Choice, materialId: string, purpose: string): TestDataPick {
  const source = data.sources[choice.source]
  const branch = source.branches[choice.branch]
  return {
    material_id: materialId,
    purpose,
    test_type_key: source.key,
    orientation: branch.orientation,
    temperature_k: branch.temperature_k,
    test_run_ids: choice.runs,
    stat: choice.stat,
  }
}

/** 재료마다 고른 카드 목록에서 이 재료 것만 바꾼다. `null` 이면 기존 카드로. */
function withCard(rows: MaterialPurposes[], materialId: string, cardId: string | null): string[] {
  return rows.flatMap((one) => (one.material_id === materialId ? cardId : one.chosen?.card_id) ?? [])
}

/** 시험 이름은 「재료__시료__시편__시험」 이다 — 재료는 화면 머리에 있으므로 뺀다. */
const shortName = (name: string) => name.split('__').slice(1).join(' · ') || name

/** 기본 처리에서 담당자가 볼 것이 나왔다(`MNX-FITTING-0058`) — 그 까닭들. 다른 오류면 `null`. */
function refusal(caught: unknown): string[] | null {
  if (!(caught instanceof ApiError) || caught.code !== 'MNX-FITTING-0058') return null
  const reasons = caught.details.reasons
  return Array.isArray(reasons) ? reasons.map((one) => plain(String(one))) : [caught.message]
}

/** 화면에는 한 줄씩만 — 처리 단계의 말은 고치는 법까지 적혀 길다. 요청서에는 다 들어간다. */
const brief = (text: string) => (text.length > 140 ? `${text.slice(0, 139)}…` : text)

function RequestLink({
  materials,
  purpose,
  lines,
  children,
}: {
  materials: string[]
  purpose: Purpose
  lines: string[]
  children: string
}) {
  return (
    <Button variant="outline" size="sm" asChild>
      <Link to={requestHref({ materials, purpose: purpose.key })} state={{ memo: lines.join('\n') }}>
        {children}
      </Link>
    </Button>
  )
}

function TestPicker({
  data,
  choice,
  materialId,
  purpose,
  onChange,
}: {
  data: TestData
  choice: Choice
  materialId: string
  purpose: Purpose
  onChange: (next: Choice) => void
}) {
  const source = data.sources[choice.source]
  const branch = source.branches[choice.branch]
  const picked = new Set(choice.runs)
  const drafts = (branch?.bundles ?? [])
    .flatMap((one) => one.runs)
    .filter((one) => !one.adopted && picked.has(one.id)).length
  const toggle = (ids: string[], on: boolean) => {
    const runs = on ? [...new Set([...choice.runs, ...ids])] : choice.runs.filter((id) => !ids.includes(id))
    // 한 건으로는 흩어짐이 없다 — 하위 · 상위를 고른 채 남기지 않는다.
    onChange({ ...choice, runs, stat: runs.length < 2 ? 'mean' : choice.stat })
  }
  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <p className="text-sm font-medium">시험 원천</p>
        <Segmented
          label="시험 원천"
          value={source.key}
          options={data.sources.map((one) => ({ key: one.key, label: one.label }))}
          onChange={(key) => {
            const at = data.sources.findIndex((one) => one.key === key)
            onChange(choose(data, at, data.sources[at].start))
          }}
        />
      </div>
      {source.reason || !branch ? (
        <div className="flex flex-wrap items-center gap-3">
          <p>{source.reason ?? '카드로 만들 수 있는 시험이 없습니다.'}</p>
          <RequestLink
            materials={[materialId]}
            purpose={purpose}
            lines={[`${source.label} 데이터로 카드를 만들지 못했습니다 — ${source.reason ?? '쓸 시험 없음'}`]}
          >
            물성카드 요청
          </RequestLink>
        </div>
      ) : (
        <>
          {source.linear_only && (
            <p
              role="note"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100"
            >
              <span className="font-medium">선형 탄성 전용 · 소성 없음.</span> {source.label}으로는
              탄성계수만 나옵니다. 항복 이후까지 풀려면 인장시험이 필요합니다.
            </p>
          )}
          {source.branches.length > 1 && (
            <div className="max-w-sm space-y-1.5">
              <Label htmlFor="easy-branch">방향 · 온도</Label>
              <select
                id="easy-branch"
                className={SELECT_CLASS}
                value={choice.branch}
                onChange={(event) => onChange(choose(data, choice.source, Number(event.target.value)))}
              >
                {source.branches.map((one, at) => (
                  <option key={`${one.orientation}${one.temperature_k}`} value={at}>
                    {one.orientation} · {one.temperature}
                  </option>
                ))}
              </select>
            </div>
          )}
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10" />
                <TableHead>시험일</TableHead>
                <TableHead>속도 · 조건</TableHead>
                <TableHead>시험</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {branch.bundles.map((bundle, at) => {
                const ids = bundle.runs.map((one) => one.id)
                const on = ids.filter((id) => picked.has(id)).length
                const name = `${bundle.day}${bundle.dated ? '' : ' (등록일)'}`
                return (
                  <TableRow key={`${bundle.day}${bundle.speed}`}>
                    <TableCell className="align-top">
                      <input
                        type="checkbox"
                        className="accent-primary size-4"
                        aria-label={`${name}${bundle.speed ? ` ${bundle.speed}` : ''} 전체`}
                        checked={on === ids.length}
                        ref={(node) => {
                          if (node) node.indeterminate = on > 0 && on < ids.length
                        }}
                        onChange={() => toggle(ids, on < ids.length)}
                      />
                    </TableCell>
                    <TableCell className="align-top font-medium">
                      {name}
                      {at === 0 && ' · 최신'}
                    </TableCell>
                    <TableCell className="align-top">{bundle.speed ?? '—'}</TableCell>
                    <TableCell className="whitespace-normal">
                      <div className="flex flex-wrap gap-x-4 gap-y-1">
                        {bundle.runs.map((run) => (
                          <label key={run.id} className="flex items-center gap-1.5">
                            <input
                              type="checkbox"
                              className="accent-primary size-4"
                              checked={picked.has(run.id)}
                              onChange={() => toggle([run.id], !picked.has(run.id))}
                            />
                            {shortName(run.name)}
                            {!run.adopted && <Badge variant="outline">채택 전</Badge>}
                          </label>
                        ))}
                      </div>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
          {source.left_out > 0 && (
            <p className="text-muted-foreground text-sm">
              {source.left_out}건은 채택 전이거나, 필요한 곡선이 없거나, 보류 중이라 뺐습니다.
            </p>
          )}
          {drafts > 0 && (
            <p className="text-sm">
              채택 전 시험 {drafts}건은 기본 처리로 계산합니다. 문제가 없으면 초안 카드가 되고, 채택은
              담당자가 합니다.
            </p>
          )}
          <div className="space-y-1.5">
            <p className="text-sm font-medium">카드에 넣을 값 — 고른 시험 {choice.runs.length}건</p>
            {source.stats.length > 1 && choice.runs.length > 1 ? (
              <Segmented
                label="카드에 넣을 값"
                value={choice.stat}
                options={source.stats}
                onChange={(stat) => onChange({ ...choice, stat })}
              />
            ) : (
              <p className="text-sm">
                평균.{' '}
                {source.stats.length > 1
                  ? '하위 · 상위는 시험이 2건 이상이어야 합니다.'
                  : '이 원천은 평균으로만 만듭니다.'}
              </p>
            )}
          </div>
        </>
      )}
    </div>
  )
}

type Mode = 'chosen' | 'card' | 'tests'

/** 재료 하나의 선택. 끝나면 그 재료가 쓸 카드(`null` 은 기존 카드)를 알린다. */
function MaterialData({
  row,
  purpose,
  action,
  onDone,
}: {
  row: MaterialPurposes
  purpose: Purpose
  action: string
  onDone: (cardId: string | null) => void
}) {
  const loaded = useResource(
    () => easyApi.testData(row.material_id, purpose.key),
    [row.material_id, purpose.key]
  )
  const [asked, setAsked] = useState<Mode | null>(null)
  const [changed, setChanged] = useState<Choice | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)
  const [refused, setRefused] = useState<string[] | null>(null)
  const data = loaded.data
  if (!data)
    return loaded.error ? (
      <div className="space-y-3">
        <ErrorNotice error={loaded.error} />
        <Button variant="outline" onClick={() => onDone(null)}>
          기존 카드로 계속
        </Button>
      </div>
    ) : (
      <Skeleton className="h-48 w-full" />
    )

  const choice =
    changed ??
    defaultChoice(data) ??
    (data.sources.length > 0 ? choose(data, 0, data.sources[0].start) : null)
  const mode: Mode = asked ?? (row.chosen ? 'chosen' : data.recommended)
  const source = choice && data.sources[choice.source]
  const short = source ? source.min_runs - (choice?.runs.length ?? 0) : 0
  const able = mode !== 'tests' || Boolean(choice && source && !source.reason && short <= 0)

  const done = async () => {
    if (mode === 'chosen') return onDone(row.chosen!.card_id)
    if (mode === 'card') return onDone(null)
    setBusy(true)
    setFailed(null)
    setRefused(null)
    try {
      onDone((await easyApi.cardFromTests(pickOf(data, choice!, row.material_id, purpose.key))).id)
    } catch (caught) {
      const reasons = refusal(caught)
      if (reasons) setRefused(reasons)
      else setFailed(caught instanceof Error ? caught : new Error('카드를 만들지 못했습니다.'))
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <Segmented<Mode>
        label="무엇을 쓸까요"
        value={mode}
        onChange={setAsked}
        options={[
          ...(row.chosen ? [{ key: 'chosen' as const, label: '앞서 고른 시험데이터' }] : []),
          { key: 'card', label: '기존 카드' },
          ...(choice ? [{ key: 'tests' as const, label: '시험데이터로 만들기' }] : []),
        ]}
      />
      {mode === 'chosen' && <p>{row.chosen!.label}</p>}
      {mode === 'card' && (
        <>
          <p>
            {data.current
              ? `${data.current.code} ${data.current.label} (${STATUS_LABELS[data.current.status] ?? data.current.status})`
              : `이 목적에 쓸 카드가 없습니다. ${choice ? '' : '카드로 만들 시험도 없습니다. '}솔버를 고르면 물성을 요청할 수 있습니다.`}
          </p>
          {data.newer && (
            <div
              role="note"
              className="flex flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100"
            >
              <span>
                이 카드보다 새로운 시험이 있습니다 — 카드의 시험일 {data.newer.card_day}, 새 시험{' '}
                {data.newer.day} ({data.newer.count}건).
              </span>
              <Button variant="outline" size="sm" onClick={() => setAsked('tests')}>
                새 시험으로 만들기
              </Button>
            </div>
          )}
        </>
      )}
      {mode === 'tests' && choice && (
        <TestPicker
          data={data}
          choice={choice}
          materialId={row.material_id}
          purpose={purpose}
          onChange={(next) => {
            setChanged(next)
            setRefused(null)
          }}
        />
      )}
      {mode === 'tests' && refused && (
        <div
          role="alert"
          className="space-y-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100"
        >
          <p className="font-medium">
            기본 처리에서 담당자가 볼 것이 나와 카드를 만들지 않았습니다.
          </p>
          <ul className="max-h-40 list-disc space-y-1 overflow-y-auto pl-5">
            {refused.map((one) => (
              <li key={one}>{brief(one)}</li>
            ))}
          </ul>
          <RequestLink
            materials={[row.material_id]}
            purpose={purpose}
            lines={['기본 처리로 카드를 만들지 못한 시험입니다.', ...refused]}
          >
            이 내용으로 요청하기
          </RequestLink>
        </div>
      )}
      <ErrorNotice error={failed} />
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={!able || busy} onClick={() => void done()}>
          {busy ? '카드 만드는 중…' : action}
        </Button>
        {mode === 'tests' && !source?.reason && short > 0 && (
          <span className="text-sm">시험을 {source?.min_runs}건 이상 고르세요.</span>
        )}
      </div>
    </div>
  )
}

/** 여러 재료 — 기본은 기존 카드. 재료마다 바꾸거나, 카드 없는 것을 한 번에 만든다. */
function ManyMaterials({
  purpose,
  rows,
  settled,
  go,
}: {
  purpose: Purpose
  rows: MaterialPurposes[]
  settled: boolean
  go: Go
}) {
  const [editing, setEditing] = useState<string | null>(null)
  const [done, setDone] = useState<number | null>(null)
  const [skipped, setSkipped] = useState<{ id: string; lines: string[] }[]>([])
  const edited = rows.find((one) => one.material_id === editing)
  const has = (row: MaterialPurposes) =>
    ['ready', 'basic'].includes(stateFor(row, purpose.key)?.state ?? 'none')
  const without = rows.filter((one) => !one.chosen && !has(one))
  const busy = done !== null

  const fill = async () => {
    let cards = rows.flatMap((one) => one.chosen?.card_id ?? [])
    const missed: typeof skipped = []
    for (const [at, row] of without.entries()) {
      setDone(at)
      try {
        const data = await easyApi.testData(row.material_id, purpose.key)
        const choice = defaultChoice(data)
        if (!choice) {
          const linear = data.sources.find((one) => one.linear_only)
          const why = linear
            ? `${linear.label}만 있습니다(선형 탄성 전용, 소성 없음)`
            : (data.sources.find((one) => one.reason)?.reason ?? '카드로 만들 시험이 없습니다')
          missed.push({ id: row.material_id, lines: [`${row.material_name} — ${why}`] })
          continue
        }
        cards = [...cards, (await easyApi.cardFromTests(pickOf(data, choice, row.material_id, purpose.key))).id]
      } catch (caught) {
        // 까닭은 시험 이름으로 시작하고, 시험 이름은 재료 이름으로 시작한다.
        const lines = refusal(caught) ?? [
          `${row.material_name} — ${caught instanceof Error ? caught.message : '실패'}`,
        ]
        missed.push({ id: row.material_id, lines })
      }
    }
    setSkipped(missed)
    setDone(null)
    go({ cards }, true)
  }

  return (
    <div className="space-y-4">
      {without.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="outline" disabled={busy || !settled} onClick={() => void fill()}>
            {busy
              ? `만드는 중… ${done} / ${without.length}`
              : `카드 없는 ${without.length}종을 최신 시험 평균으로 만들기`}
          </Button>
        </div>
      )}
      {skipped.length > 0 && (
        <div role="status" className="space-y-2 text-sm">
          <ul className="max-h-40 list-disc overflow-y-auto pl-5">
            {skipped.flatMap((one) => one.lines).map((one) => (
              <li key={one}>{brief(one)}</li>
            ))}
          </ul>
          <RequestLink
            materials={skipped.map((one) => one.id)}
            purpose={purpose}
            lines={['기본 처리로 카드를 만들지 못한 재료입니다.', ...skipped.flatMap((one) => one.lines)]}
          >
            {`못 만든 ${skipped.length}종 요청하기`}
          </RequestLink>
        </div>
      )}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>재료</TableHead>
            <TableHead>쓸 데이터</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.material_id}>
              <TableCell className="font-medium">{row.material_name}</TableCell>
              <TableCell>{row.chosen?.label ?? (has(row) ? '기존 카드' : '카드 없음')}</TableCell>
              <TableCell className="text-right">
                <Button
                  variant="outline"
                  size="sm"
                  aria-label={`${row.material_name} 시험데이터 고르기`}
                  disabled={busy || !settled}
                  onClick={() => setEditing(row.material_id)}
                >
                  고르기
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Button disabled={busy || !settled} onClick={() => go({ step: 'solver' })}>
        다음
      </Button>
      {edited && (
        <Dialog open onOpenChange={(open) => !open && setEditing(null)}>
          <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-3xl">
            <DialogHeader>
              <DialogTitle>{edited.material_name} — 시험데이터</DialogTitle>
              <DialogDescription>이 재료의 카드를 어느 시험으로 만들지 고릅니다.</DialogDescription>
            </DialogHeader>
            <MaterialData
              row={edited}
              purpose={purpose}
              action="적용"
              onDone={(cardId) => {
                setEditing(null)
                go({ cards: withCard(rows, edited.material_id, cardId) }, true)
              }}
            />
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
}

export function DataStep({
  flow,
  purpose,
  rows,
  settled,
  go,
}: {
  flow: Flow
  purpose: Purpose
  rows: MaterialPurposes[]
  /** `rows` 가 지금 고른 재료 · 카드의 답인가. 아니면 앞서 고른 것이 빠져 보인다. */
  settled: boolean
  go: Go
}) {
  return (
    <>
      <h2 className="mb-3 font-medium">어느 시험데이터를 쓰나요?</h2>
      <Card>
        <CardHeader>
          <CardTitle>
            {flow.materials.length > 1 ? `재료 ${rows.length}종` : rows[0].material_name}
          </CardTitle>
          <p className="text-muted-foreground">
            {flow.materials.length > 1
              ? '고르지 않은 재료는 기존 카드를 씁니다.'
              : '확정된 카드가 있으면 그 카드, 없으면 가장 최근 시험의 평균이 기본입니다.'}
          </p>
        </CardHeader>
        <CardContent>
          {flow.materials.length > 1 ? (
            <ManyMaterials purpose={purpose} rows={rows} settled={settled} go={go} />
          ) : settled ? (
            <MaterialData
              key={rows[0].material_id}
              row={rows[0]}
              purpose={purpose}
              action="다음"
              onDone={(cardId) => go({ cards: cardId ? [cardId] : [], step: 'solver' })}
            />
          ) : (
            <Skeleton className="h-48 w-full" />
          )}
        </CardContent>
      </Card>
    </>
  )
}
