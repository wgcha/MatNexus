/**
 * 역공학 실행 — 시험을 골라 돌리고, 지난 실행을 본다(ADR 0110).
 *
 * **재료 화면이 아니라 여기인 까닭**: 역공학의 결과는 잰 값이 아니라 추정값이고, 다음 대상은 층이
 * 여럿인 구성이라 재료 하나에 속하지 않는다. 지금은 단일 재료를 「층이 하나인 구성」 으로 돌린다.
 *
 * 절차 목록과 넣을 값은 서버가 준다(`/groups/kinds?place=inverse`) — 절차가 늘어도 이 화면은 안 고친다.
 */

import { useState } from 'react'
import { Play } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'

import { MaterialPicker } from '@/modules/commissions/SamplePicker'
import { compositeApi } from '@/modules/composite/api'
import { PAGE, layerNames, percent, when } from '@/modules/composite/format'
import { LayerTable, Pager, UnverifiedBadge } from '@/modules/composite/parts'
import type { Material } from '@/modules/materials/api'
import { groupsApi } from '@/modules/materials/api.groups'
import { testsApi } from '@/modules/tests/api'
import { fetchAll } from '@/shared/api/paging'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import { Input } from '@/shared/components/ui/input'
import { Label } from '@/shared/components/ui/label'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'
import { useRowSelection } from '@/shared/hooks/useRowSelection'
import { unreadableMessage, unreadableNumbers } from '@/shared/units'

const SELECT = 'border-input bg-background h-9 w-full rounded-md border px-2 text-sm'

export default function InversePage() {
  const navigate = useNavigate()
  const [material, setMaterial] = useState<Material | null>(null)
  const [kind, setKind] = useState('')
  const [options, setOptions] = useState<Record<string, string>>({})
  const [offset, setOffset] = useState(0)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)

  const procedures = useResource(() => compositeApi.procedures(), [])
  const history = useResource(() => compositeApi.runs({ limit: PAGE, offset }), [offset])
  const tests = useResource(
    () =>
      material
        ? fetchAll((limit, at) =>
            testsApi.runs({ material_id: material.id, readable: true, limit, offset: at })
          )
        : Promise.resolve(null),
    [material?.id]
  )

  const chosen =
    (procedures.data ?? []).find((one) => one.id === kind) ?? (procedures.data ?? [])[0]
  const matched = (tests.data?.items ?? []).filter((run) =>
    chosen?.applies_to.includes(run.test_type_key)
  )
  const candidates = matched.filter((run) => run.adopted_result_id)
  const selection = useRowSelection(candidates.map((run) => run.id))

  const missing = (chosen?.params ?? []).filter(
    (one) => one.required && !(options[one.name] ?? '').trim()
  )
  const few = selection.chosen.length < (chosen?.min_members ?? 1)

  async function run() {
    if (!chosen) return
    const wrong = unreadableNumbers(
      chosen.params
        .filter((one) => one.type === 'float' || one.type === 'int')
        .map((one) => [one.label, options[one.name] ?? ''])
    )
    if (wrong.length > 0) {
      setFailed(new Error(unreadableMessage(wrong)))
      return
    }
    setBusy(true)
    setFailed(null)
    try {
      const made = await groupsApi.create({
        plugin_id: chosen.id,
        run_ids: selection.chosen,
        options: Object.fromEntries(
          Object.entries(options).filter(([, value]) => value.trim() !== '')
        ),
      })
      navigate(`/composite/inverse/${made.id}`)
    } catch (caught) {
      setFailed(caught instanceof Error ? caught : new Error('계산하지 못했습니다.'))
      setBusy(false)
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="역공학 실행"
        description="시험의 하중-처짐에 맞는 물성을 거꾸로 찾습니다. 결과는 잰 값이 아니라 추정값입니다."
      />

      <section className="space-y-4 rounded-md border p-4" aria-label="새 실행">
        <ErrorNotice error={procedures.error ?? tests.error ?? failed} />
        <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div className="space-y-4">
            <MaterialPicker
              idPrefix="inverse"
              value={material}
              onChange={(next) => {
                setMaterial(next)
                selection.clear()
                setFailed(null)
              }}
            />
            {material && tests.data && candidates.length === 0 && (
              <EmptyState
                title="쓸 수 있는 시험이 없습니다."
                hint={
                  matched.length > 0
                    ? `이 절차에 맞는 시험 ${matched.length}건에 채택된 처리 결과가 없습니다. 시험을 처리하고 결과를 채택하세요.`
                    : '이 재료에 이 절차가 받는 종류의 시험이 없습니다.'
                }
                action={
                  <Link to={`/materials/${material.id}`} className="text-sm underline">
                    재료 상세로 가기
                  </Link>
                }
              />
            )}
            {candidates.length > 0 && (
              <div className="space-y-1.5">
                <Label>시험</Label>
                <div className="max-h-72 overflow-y-auto rounded-md border">
                  <Table aria-label="쓸 시험" className="text-sm">
                    <TableHeader>
                      <TableRow>
                        <TableHead className="w-8" />
                        <TableHead>시험</TableHead>
                        <TableHead>시험일</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {candidates.map((one) => (
                        <TableRow key={one.id}>
                          <TableCell>
                            <input
                              type="checkbox"
                              aria-label={`${one.record_name} 선택`}
                              checked={selection.picked.has(one.id)}
                              onChange={() => undefined}
                              onClick={(event) => selection.toggle(one.id, event)}
                            />
                          </TableCell>
                          <TableCell>
                            <Link to={`/test-runs/${one.id}`} className="hover:underline">
                              {one.record_name}
                            </Link>
                          </TableCell>
                          <TableCell>{one.tested_at ? when(one.tested_at) : '없음'}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
                {matched.length > candidates.length && (
                  <p className="text-muted-foreground text-xs">
                    채택된 처리 결과가 없는 {matched.length - candidates.length}건은 뺐습니다.
                  </p>
                )}
              </div>
            )}
            {material && candidates.length > 0 && (
              <div className="space-y-1.5">
                <Label>구성</Label>
                <div className="rounded-md border">
                  <LayerTable
                    layers={[{ position: 1, material_name: material.record_name, estimated: true }]}
                  />
                </div>
                <p className="text-muted-foreground text-xs">
                  지금은 시편 전체를 한 층으로 봅니다. 두께는 시험의 시편 치수를 씁니다.
                </p>
              </div>
            )}
          </div>

          <div className="space-y-4">
            <div className="space-y-1.5">
              <div className="flex items-center gap-2">
                <Label htmlFor="inverse-kind">절차</Label>
                <UnverifiedBadge reason={chosen?.verification} />
              </div>
              <select
                id="inverse-kind"
                className={SELECT}
                value={chosen?.id ?? ''}
                onChange={(event) => {
                  setKind(event.target.value)
                  setOptions({})
                  selection.clear()
                }}
              >
                {(procedures.data ?? []).map((one) => (
                  <option key={one.id} value={one.id}>
                    {one.label}
                  </option>
                ))}
              </select>
              {chosen?.verification && (
                <p className="text-muted-foreground text-xs">{chosen.verification}</p>
              )}
            </div>
            {(chosen?.params ?? []).map((param) => {
              const id = `inverse-${param.name}`
              const value = options[param.name] ?? String(param.default ?? '')
              const set = (next: string) => setOptions((now) => ({ ...now, [param.name]: next }))
              return (
                <div key={param.name} className="space-y-1.5">
                  <Label htmlFor={id}>
                    {param.label}
                    {param.required && <span className="text-destructive"> *</span>}
                  </Label>
                  {(param.choices ?? []).length > 0 ? (
                    <select
                      id={id}
                      className={SELECT}
                      value={value}
                      onChange={(event) => set(event.target.value)}
                    >
                      {param.default == null && <option value="">고르세요</option>}
                      {(param.choices ?? []).map((one) => (
                        <option key={one} value={one}>
                          {param.choice_labels?.[one] ?? one}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <Input
                      id={id}
                      inputMode="decimal"
                      value={value}
                      placeholder="비워도 됩니다"
                      onChange={(event) => set(event.target.value)}
                    />
                  )}
                  {param.help && <p className="text-muted-foreground text-xs">{param.help}</p>}
                </div>
              )
            })}
            <div className="flex items-center gap-3">
              <Button
                onClick={() => void run()}
                disabled={busy || !chosen || few || missing.length > 0}
              >
                <Play className="size-4" />
                {busy ? '계산하는 중…' : `시험 ${selection.chosen.length}건으로 실행`}
              </Button>
              {!busy && (few || missing.length > 0) && (
                <span className="text-muted-foreground text-xs">
                  {few ? '시험을 고르세요.' : `${missing[0].label}을 고르세요.`}
                </span>
              )}
            </div>
          </div>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-base font-semibold">지난 실행</h2>
        <ErrorNotice error={history.error} />
        {history.data?.total === 0 && <EmptyState title="아직 실행한 것이 없습니다." />}
        {history.data && history.data.total > 0 && (
          <Table aria-label="지난 실행" className="text-sm">
            <TableHeader>
              <TableRow>
                <TableHead>실행일</TableHead>
                <TableHead>구성</TableHead>
                <TableHead>절차</TableHead>
                <TableHead>시험</TableHead>
                <TableHead>하중 오차</TableHead>
                <TableHead>경고</TableHead>
                <TableHead>실행한 사람</TableHead>
                <TableHead>메모</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {history.data.items.map((one) => (
                <TableRow key={one.id}>
                  <TableCell>
                    <Link to={`/composite/inverse/${one.id}`} className="underline">
                      {when(one.created_at)}
                    </Link>
                  </TableCell>
                  <TableCell>{layerNames(one)}</TableCell>
                  <TableCell>
                    <span className="mr-2">{one.label}</span>
                    <UnverifiedBadge reason={one.verification} />
                  </TableCell>
                  <TableCell>{one.test_count}건</TableCell>
                  <TableCell>{percent(one.values.force_rmse)}</TableCell>
                  <TableCell>{one.warning_count > 0 ? `${one.warning_count}건` : '없음'}</TableCell>
                  <TableCell>{one.created_by_name ?? '없음'}</TableCell>
                  <TableCell>{one.note ?? ''}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        <Pager total={history.data?.total ?? 0} offset={offset} onMove={setOffset} />
      </section>
    </div>
  )
}
