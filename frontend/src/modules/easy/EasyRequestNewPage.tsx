/**
 * 물성카드 요청 — **고른 것으로 채워진 측정 의뢰서.**
 *
 * 새 절차를 만들지 않는다: 내면 기존 측정 의뢰(`/commissions`)가 한 건 서고, 접수 · 진행 ·
 * 결과 전달은 지금까지와 똑같이 흐른다. 여기서 하는 일은 무엇이 모자란지 채워 주는 것이다.
 */

import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'

import { commissionsApi } from '@/modules/commissions/api'
import type { CommissionItemIn } from '@/modules/commissions/api'
import { easyApi, shortfall, stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, Purpose, SolverState } from '@/modules/easy/api'
import { readFlow } from '@/modules/easy/flow'
import { SELECT_CLASS } from '@/modules/easy/parts'
import { useRemembered } from '@/modules/easy/store'
import { materialsApi } from '@/modules/materials/api'
import { workspacesApi } from '@/modules/workspaces/api'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import { Input } from '@/shared/components/ui/input'
import { Label } from '@/shared/components/ui/label'
import { Textarea } from '@/shared/components/ui/textarea'
import { useResource } from '@/shared/hooks/useResource'

/** 의뢰 한 건의 항목 상한(`CommissionCreateRequest.items`). */
const ITEM_LIMIT = 50
const MEMO_LIMIT = 5000

/** 무엇을 재 달라고 적을지 — 모자란 물성마다 한 줄, 모르면 목적의 물성모델을 적는다. */
export function requestItems(
  rows: MaterialPurposes[],
  purpose: Purpose | undefined,
  solver: string
): string[] {
  const whole = purpose ? `${purpose.label} 해석용 물성 — ${purpose.models}` : '해석용 물성카드'
  if (rows.length === 0) return [whole]
  const many = rows.length > 1
  const lines = rows.flatMap((row) => {
    // 솔버가 「미정」 이면 형식을 모른다 — 목적의 물성모델로 적는다.
    const state = purpose && solver
      ? (stateFor(row, purpose.key, solver) as SolverState | undefined)
      : undefined
    const missing = shortfall(state)
    const head = many ? `${row.material_name}: ` : ''
    return missing.length > 0
      ? missing.map(
          (one) => `${head}${one.label}${one.has_data ? ' (시험 데이터 있음 — 카드 작성 필요)' : ''}`
        )
      : [`${head}${whole}`]
  })
  if (lines.length <= ITEM_LIMIT) return lines
  // 재료마다 한 줄로 줄인다. 그래도 넘으면 마지막 줄이 나머지를 든다 — 말없이 자르지 않는다.
  const short = rows.map((row) => `${row.material_name}: ${whole}`)
  return short.length <= ITEM_LIMIT
    ? short
    : [...short.slice(0, ITEM_LIMIT - 1), `그 밖의 재료 ${short.length - ITEM_LIMIT + 1}종: ${whole}`]
}

const cut = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text)

export default function EasyRequestNewPage() {
  const [params] = useSearchParams()
  const asked = readFlow(params)
  const navigate = useNavigate()
  const purposes = useResource(() => easyApi.purposes(), [])
  const states = useResource(() => easyApi.readiness(asked.materials), [asked.materials.join()])
  const labs = useResource(() => workspacesApi.options(), [])

  const [name, setName] = useState('')
  const [purposeKey, setPurpose] = useState(asked.purpose)
  const [solver, setSolver] = useState(asked.solver)
  const [lastLab, rememberLab] = useRemembered('lab')
  const [pickedLab, setLab] = useState<string | null>(null)
  const [due, setDue] = useState('')
  // 시험데이터 단계에서 넘어왔으면 카드를 못 만든 까닭이 적혀 있다.
  const given = (useLocation().state as { memo?: string } | null)?.memo ?? ''
  const [memo, setMemo] = useState(() => cut(given, MEMO_LIMIT))
  const [dropped, setDropped] = useState<Set<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)

  const rows = states.data ?? []
  const purpose = purposes.data?.find((one) => one.key === purposeKey)
  const solvers = [
    ...(purpose?.solvers ?? []),
    ...(purpose?.unsupported ?? []).map((label) => ({ key: label, label })),
  ]
  const solverLabel = solvers.find((one) => one.key === solver)?.label ?? ''
  const lab =
    pickedLab ?? (labs.data?.some((one) => one.slug === lastLab) ? (lastLab ?? '') : '')
  const lines = requestItems(rows, purpose, solver)
  const items = lines.filter((one) => !dropped.has(one))

  const subject =
    rows.length === 0
      ? name.trim()
      : rows.length === 1
        ? rows[0].material_name
        : `${rows[0].material_name} 외 ${rows.length - 1}종`
  const lacking = [
    ...(asked.materials.length > 0 && !states.data ? ['재료 정보'] : []),
    ...(subject ? [] : ['재료']),
    ...(purpose ? [] : ['사용목적']),
    ...(lab ? [] : ['받는 부서']),
    ...(items.length > 0 ? [] : ['필요한 물성']),
  ]

  const submit = async () => {
    if (lacking.length > 0 || !purpose) return
    setBusy(true)
    setFailed(null)
    try {
      // **시료가 하나뿐이면 그 시료에 건다** — 받는 쪽이 재료를 다시 찾지 않는다. 여럿이면
      // 어느 시료인지는 받는 쪽이 정한다(재료 이름과 번호를 적어 보낸다).
      const samples = rows.length === 1 ? await materialsApi.samples(rows[0].material_id) : []
      const hint = rows.length
        ? rows.map((one) => `${one.material_name} (${one.material_code})`).join('\n')
        : name.trim()
      const made = await commissionsApi.create({
        title: cut(`${subject} · ${purpose.label}${solverLabel && ` · ${solverLabel}`}`, 200),
        purpose: [
          `사용목적: ${purpose.label} (${purpose.hint})`,
          `솔버: ${solverLabel || '미정'}`,
          `필요한 물성모델: ${purpose.models}`,
          ...(memo.trim() ? ['', memo.trim()] : []),
        ].join('\n'),
        sample_id: samples.length === 1 ? samples[0].id : null,
        material_hint: samples.length === 1 ? null : cut(hint, 2000),
        lab_workspace_slug: lab,
        due_on: due || null,
        priority: 'normal',
        items: items.map(
          (one): CommissionItemIn => ({ property_hint: cut(one, 500), count: 1 })
        ),
        submit: true,
      })
      rememberLab(lab)
      navigate(`/commissions/${made.id}`)
    } catch (caught) {
      setFailed(caught instanceof Error ? caught : new Error('요청을 내지 못했습니다.'))
      setBusy(false)
    }
  }

  return (
    <div>
      <PageHeader
        title="물성카드 요청"
        description="내면 받는 부서에 측정 의뢰로 접수됩니다. 진행 상황은 「내 요청」 에서 봅니다."
      />
      <ErrorNotice error={purposes.error ?? states.error ?? labs.error} className="mb-4" />
      <form
        className="grid items-start grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]"
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        <Card>
          <CardContent className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="easy-req-material">재료</Label>
              {asked.materials.length > 0 ? (
                <p id="easy-req-material">
                  {rows.map((one) => one.material_name).join(', ') || '불러오는 중…'}
                </p>
              ) : (
                <>
                  <Input
                    id="easy-req-material"
                    value={name}
                    maxLength={200}
                    placeholder="재료명과 등급, 아는 만큼"
                    onChange={(event) => setName(event.target.value)}
                  />
                  <p className="text-muted-foreground">
                    등록된 재료면{' '}
                    <Link to="/easy/cards" className="underline">
                      재료 찾기
                    </Link>
                    에서 골라 오세요 — 모자란 물성이 저절로 채워집니다.
                  </p>
                </>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="easy-req-purpose">사용목적</Label>
                <select
                  id="easy-req-purpose"
                  className={SELECT_CLASS}
                  value={purposeKey}
                  onChange={(event) => {
                    setPurpose(event.target.value)
                    setSolver('')
                  }}
                >
                  <option value="">고르세요</option>
                  {(purposes.data ?? []).map((one) => (
                    <option key={one.key} value={one.key}>
                      {one.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="easy-req-solver">솔버</Label>
                <select
                  id="easy-req-solver"
                  className={SELECT_CLASS}
                  value={solver}
                  onChange={(event) => setSolver(event.target.value)}
                >
                  <option value="">미정</option>
                  {solvers.map((one) => (
                    <option key={one.key} value={one.key}>
                      {one.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="easy-req-lab">받는 부서</Label>
                <select
                  id="easy-req-lab"
                  className={SELECT_CLASS}
                  value={lab}
                  onChange={(event) => setLab(event.target.value)}
                >
                  <option value="">고르세요</option>
                  {(labs.data ?? []).map((one) => (
                    <option key={one.slug} value={one.slug}>
                      {one.path || one.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="easy-req-due">언제까지(선택)</Label>
                <Input
                  id="easy-req-due"
                  type="date"
                  value={due}
                  onChange={(event) => setDue(event.target.value)}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="easy-req-memo">추가로 알릴 것(선택)</Label>
              <Textarea
                id="easy-req-memo"
                rows={4}
                maxLength={MEMO_LIMIT}
                value={memo}
                placeholder="예: 60 °C 까지 필요, 두께 1.2"
                onChange={(event) => setMemo(event.target.value)}
              />
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>필요한 물성 {items.length}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <ul className="max-h-80 space-y-1.5 overflow-y-auto">
              {lines.map((one) => (
                <li key={one}>
                  <label className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      className="accent-primary mt-0.5 size-4 shrink-0"
                      checked={!dropped.has(one)}
                      onChange={() =>
                        setDropped((now) => {
                          const next = new Set(now)
                          if (!next.delete(one)) next.add(one)
                          return next
                        })
                      }
                    />
                    <span>{one}</span>
                  </label>
                </li>
              ))}
            </ul>
            <ErrorNotice error={failed} />
            <Button type="submit" className="w-full" disabled={busy || lacking.length > 0}>
              {busy ? '보내는 중…' : '요청 보내기'}
            </Button>
            {lacking.length > 0 && (
              <p className="text-muted-foreground">아직 필요한 것: {lacking.join(', ')}</p>
            )}
          </CardContent>
        </Card>
      </form>
    </div>
  )
}
