/** 5단계(재료 하나) — 판단에 필요한 것과 받기. 나머지는 「고급에서 열기」. */

import { useState } from 'react'
import { ArrowUpRight, Download, ShoppingBasket } from 'lucide-react'
import { Link } from 'react-router-dom'

import { CardCurve } from '@/modules/easy/CardCurve'
import { easyApi, pickFormat, saveText, shortfall, stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, Purpose, SolverState, State } from '@/modules/easy/api'
import { requestHref } from '@/modules/easy/flow'
import type { Flow } from '@/modules/easy/flow'
import { SubstituteCard } from '@/modules/easy/Substitutes'
import { BasketDialog, SELECT_CLASS, Segmented, StateBadge, plain } from '@/modules/easy/parts'
import { useRecent, useRemembered } from '@/modules/easy/store'
import { STATUS_LABELS, fittingApi } from '@/modules/fitting/api'
import { CardBlocks } from '@/modules/fitting/CardBlocks'
import { chosenSystem, unitSystemsApi } from '@/shared/api/unitSystems'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Badge } from '@/shared/components/ui/badge'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import { Input } from '@/shared/components/ui/input'
import { Label } from '@/shared/components/ui/label'
import { Skeleton } from '@/shared/components/ui/skeleton'
import { useResource } from '@/shared/hooks/useResource'
import { rememberMode } from '@/shared/layout/mode'

export function useUnits() {
  const [stored, remember] = useRemembered('units')
  const systems = useResource(() => unitSystemsApi.list(), [])
  return {
    systems: systems.data ?? [],
    system: chosenSystem(systems.data ?? [], stored),
    remember,
    error: systems.error,
  }
}

export function UnitPicker({ units }: { units: ReturnType<typeof useUnits> }) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor="easy-units">단위계</Label>
      <select
        id="easy-units"
        className={SELECT_CLASS}
        value={units.system?.key ?? ''}
        onChange={(event) => units.remember(event.target.value)}
      >
        {units.systems.map((one) => (
          <option key={one.key} value={one.key}>
            {one.label}
          </option>
        ))}
      </select>
    </div>
  )
}

/** 재료 번호 칸. 비면 `null`, 숫자가 아니거나 0 이하면 `undefined`. */
export function readMid(text: string): number | null | undefined {
  if (!text.trim()) return null
  const value = Number(text)
  return Number.isInteger(value) && value > 0 ? value : undefined
}

function NoCard({
  flow,
  row,
  purpose,
  state,
  go,
}: {
  flow: Flow
  row: MaterialPurposes
  purpose: Purpose
  state: SolverState | undefined
  go: (change: Partial<Flow>) => void
}) {
  const units = useUnits()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const missing = shortfall(state)
  const literature = async () => {
    const format = state?.formats[0]?.key
    if (!format || !row.catalog_material_id) return
    setBusy(true)
    setError(null)
    try {
      const made = await easyApi.deck(
        [
          {
            mid: 1,
            name: row.material_name,
            catalog_material_id: row.catalog_material_id,
            synthesize: false,
          },
        ],
        format,
        units.system?.key ?? null
      )
      if (made.literature_count === 0)
        throw new Error(made.skipped[0]?.why ?? '문헌 값으로 만들 수 없습니다.')
      saveText(made.text, made.filename)
    } catch (caught) {
      setError(caught instanceof Error ? caught : new Error('파일을 만들지 못했습니다.'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {purpose.label} · {state?.label ?? flow.solver}{' '}
          {row.chosen ? '카드를 고른 시험데이터로는 만들 수 없습니다' : '카드가 아직 없습니다'}
        </CardTitle>
        <p className="text-muted-foreground">
          {row.chosen
            ? row.chosen.lacks.length > 0
              ? `이 재료에 ${row.chosen.lacks.join(' · ')} 값이 없습니다. 재료에 값을 적고 시험데이터를 다시 고르면 됩니다.`
              : '아래 물성이 있는 시험이 더 필요합니다.'
            : state?.state === 'data'
              ? '시험 데이터는 있습니다. 카드만 만들면 되니 요청하면 빠릅니다.'
              : '필요한 물성을 요청하면 받는 부서가 시험부터 진행합니다.'}
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        {missing.length > 0 && (
          <ul className="space-y-1">
            {missing.map((one) => (
              <li key={one.label}>
                <span className="font-medium">{one.label}</span>{' '}
                {one.has_data ? '— 시험 데이터 있음' : one.tests.length > 0 && `— ${one.tests.join(', ')} 필요`}
              </li>
            ))}
          </ul>
        )}
        <ErrorNotice error={error} />
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => go({ step: 'data' })}>
            시험데이터 고르기
          </Button>
          <Button asChild>
            <Link to={requestHref(flow)}>물성카드 요청</Link>
          </Button>
          {row.catalog_material_id && (
            <Button variant="outline" disabled={busy || !units.system} onClick={() => void literature()}>
              문헌 값으로 받기 ({row.catalog_material_name})
            </Button>
          )}
        </div>
        {row.catalog_material_id && (
          <p className="text-muted-foreground text-sm">
            문헌 값은 탄성 물성만 실립니다. 사내에서 잰 값이 아닙니다.
          </p>
        )}
      </CardContent>
    </Card>
  )
}

export function CardStep({
  flow,
  row,
  purpose,
  go,
}: {
  flow: Flow
  row: MaterialPurposes
  purpose: Purpose
  go: (change: Partial<Flow>) => void
}) {
  const state = stateFor(row, purpose.key, flow.solver) as SolverState | undefined
  const [wanted, setWanted] = useState<string | null>(null)
  const ready = (state?.formats ?? []).filter((one) => one.ready && one.card_id)
  const format = ready.find((one) => one.key === wanted) ?? pickFormat(state)
  return (
    <>
      {format?.card_id ? (
        <Ready
          key={format.key}
          flow={flow}
          row={row}
          purpose={purpose}
          state={state!}
          format={format}
          ready={ready}
          onFormat={setWanted}
        />
      ) : (
        <NoCard flow={flow} row={row} purpose={purpose} state={state} go={go} />
      )}
      {/* 기본 카드뿐이어도 권한다 — 목적에 맞는 카드는 없는 것이다. */}
      {state?.state !== 'ready' && (
        <SubstituteCard
          materialId={row.material_id}
          materialName={row.material_name}
          purpose={purpose}
          solver={flow.solver}
          action="카드 보기"
          onPick={(id) => go({ materials: [id], instead: row.material_id })}
        />
      )}
    </>
  )
}

function Ready({
  flow,
  row,
  purpose,
  state,
  format,
  ready,
  onFormat,
}: {
  flow: Flow
  row: MaterialPurposes
  purpose: Purpose
  state: SolverState
  format: SolverState['formats'][number]
  ready: SolverState['formats']
  onFormat: (key: string) => void
}) {
  const cardId = format.card_id!
  const units = useUnits()
  const { add } = useRecent()
  const [view, setView] = useState<'values' | 'file'>('values')
  const [mid, setMid] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)
  const [saving, setSaving] = useState(false)

  const formats = useResource(() => fittingApi.formats(), [])
  const specs = useResource(() => fittingApi.blocks(), [])
  const card = useResource(() => fittingApi.card(cardId), [cardId])
  const lineage = useResource(() => easyApi.lineage(cardId), [cardId])
  const target = formats.data?.find((one) => one.key === format.key) ?? null
  const system = units.system
  const layout = useResource(
    () => (target && system ? fittingApi.layout(cardId, target, system) : Promise.resolve(null)),
    [cardId, target?.key, system?.key]
  )
  const midValue = readMid(mid)
  const basic = format.level === 'basic'
  const declared = (lineage.data?.values ?? []).filter((one) =>
    // 시험에서 나온 값이 아닌 것 — 출처 코드는 카드 모듈의 규약이다(`CardBlocks` 의 이름표).
    /^(declared|manual|material)/.test(one.source)
  )

  const download = async () => {
    if (!target || !system || midValue === undefined) return
    setBusy(true)
    setFailed(null)
    try {
      await easyApi.downloadCard(cardId, target, row.material_name, system, midValue)
      add({
        at: new Date().toISOString(),
        label: row.material_name,
        purpose: purpose.key,
        solver: flow.solver,
        shown: `${purpose.label} · ${state.label}`,
        materials: [row.material_id],
        chosen: row.chosen ? [row.chosen.card_id] : [],
        cards: [{ material_id: row.material_id, format: format.key, card_id: cardId }],
      })
      setDone(true)
    } catch (caught) {
      setFailed(caught instanceof Error ? caught : new Error('내려받지 못했습니다.'))
    } finally {
      setBusy(false)
    }
  }

  const source = card.data?.source as
    | { selection?: { stat?: string }; unadopted?: string[] }
    | undefined
  const selection = source?.selection
  const drafts = source?.unadopted?.length ?? 0
  const cautions = [
    ...(drafts > 0
      ? [`채택 전 시험 ${drafts}건을 기본 처리한 값 — 담당자가 아직 채택하지 않았습니다`]
      : []),
    ...(['lower', 'upper'].includes(selection?.stat ?? '')
      ? ['하위 · 상위는 곡선에만 걸립니다. 탄성계수와 밀도는 평균값 또는 재료에 적은 값입니다']
      : []),
    ...(basic && purpose.basic_note ? [purpose.basic_note] : []),
    ...(format.card_status === 'published' ? [] : ['초안 카드 — 아직 확정(검토)되지 않은 값']),
    ...(card.data?.problem ? [card.data.problem] : []),
    ...(layout.data && !layout.data.ok && layout.data.error ? [layout.data.error] : []),
    ...(layout.data?.notes ?? []),
  ]

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h2 className="mr-1 text-lg font-semibold">{format.label}</h2>
        <StateBadge state={(basic ? 'basic' : 'ready') as State} />
        <Badge variant="outline">
          {format.card_code} · {STATUS_LABELS[format.card_status ?? ''] ?? format.card_status}
        </Badge>
        <Button variant="link" className="ml-auto" asChild>
          <Link
            to={`/materials/${row.material_id}?tab=cards`}
            onClick={() => rememberMode('advanced')}
          >
            고급에서 열기
            <ArrowUpRight />
          </Link>
        </Button>
      </div>
      <div className="grid items-start grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Card>
          <CardHeader>
            <Segmented
              label="보기"
              value={view}
              onChange={setView}
              options={[
                { key: 'values', label: '물성 값' },
                { key: 'file', label: '파일 미리보기' },
              ]}
            />
          </CardHeader>
          <CardContent>
            {view === 'values' ? (
              <>
                <ErrorNotice error={card.error ?? specs.error} />
                {card.data && specs.data ? (
                  <div className="space-y-4">
                    <CardCurve specs={specs.data} card={card.data} />
                    <CardBlocks specs={specs.data} card={card.data} plotsOpen />
                  </div>
                ) : (
                  !card.error && !specs.error && <Skeleton className="h-64 w-full" />
                )}
              </>
            ) : (
              <>
                <ErrorNotice error={layout.error ?? formats.error} />
                <pre className="bg-muted max-h-[36rem] overflow-auto rounded-md p-3 font-mono text-xs">
                  {layout.data?.text || (layout.loading ? '불러오는 중…' : '미리 볼 내용이 없습니다.')}
                </pre>
                {layout.data?.truncated && (
                  <p className="text-muted-foreground mt-2">앞부분만 표시했습니다. 받은 파일에는 전부 있습니다.</p>
                )}
              </>
            )}
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>받기</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {ready.length > 1 && (
                <div className="space-y-1.5">
                  <Label htmlFor="easy-format">물성모델</Label>
                  <select
                    id="easy-format"
                    className={SELECT_CLASS}
                    value={format.key}
                    onChange={(event) => onFormat(event.target.value)}
                  >
                    {ready.map((one) => (
                      <option key={one.key} value={one.key}>
                        {one.label}
                        {one.level === 'basic' ? ' (기본)' : ''}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              {target?.fixed_units ? (
                <p>단위계: 이 형식은 {target.fixed_units} 로 고정</p>
              ) : (
                <UnitPicker units={units} />
              )}
              <div className="space-y-1.5">
                <Label htmlFor="easy-mid">재료 번호(MID)</Label>
                <Input
                  id="easy-mid"
                  inputMode="numeric"
                  value={mid}
                  placeholder={lineage.data ? `비우면 ${lineage.data.default_mid}` : '비우면 자동'}
                  aria-invalid={midValue === undefined}
                  onChange={(event) => setMid(event.target.value)}
                />
              </div>
              <ErrorNotice error={failed ?? units.error} />
              <Button
                className="w-full"
                disabled={busy || !target || !system || midValue === undefined}
                onClick={() => void download()}
              >
                <Download />
                {busy ? '받는 중…' : `.${format.extension} 받기`}
              </Button>
              {done && <p className="text-emerald-700 dark:text-emerald-400">받았습니다. 홈의 「최근 받은 카드」 에 남습니다.</p>}
              <Button variant="outline" className="w-full" onClick={() => setSaving(true)}>
                <ShoppingBasket />
                바구니에 담기
              </Button>
              {basic && (
                <Button variant="outline" className="w-full" asChild>
                  <Link to={requestHref(flow)}>목적에 맞는 카드 요청</Link>
                </Button>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>근거</CardTitle>
            </CardHeader>
            <CardContent className="space-y-1">
              <ErrorNotice error={lineage.error} />
              {row.chosen && <p className="font-medium">{row.chosen.label}</p>}
              {lineage.data && (
                <>
                  <p>
                    {lineage.data.test_runs.length > 0
                      ? `${lineage.data.test_type ?? '사내 시험'} ${lineage.data.test_runs.length}건`
                      : '이어진 사내 시험 없음'}
                    {lineage.data.orientation && ` · ${lineage.data.orientation} 방향`}
                  </p>
                  {declared.length > 0 && lineage.data.test_runs.length > 0 && (
                    <p>
                      시험 밖에서 온 값: {[...new Set(declared.map((one) => one.label))].join(', ')}
                    </p>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          {cautions.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>쓸 때 주의</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="max-h-80 list-disc space-y-1 overflow-y-auto pl-4">
                  {[...new Set(cautions.map(plain))].map((one) => (
                    <li key={one}>{one}</li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
      {saving && <BasketDialog materials={[row.material_id]} onClose={() => setSaving(false)} />}
    </>
  )
}
