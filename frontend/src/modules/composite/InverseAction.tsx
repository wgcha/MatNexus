/**
 * 시험 「처리」 탭의 「역공학 처리」 — **단추 하나로 돈다**(ADR 0110).
 *
 * 치수 · 롤러 · 재료 값은 등록된 것을 서버가 모아 온다. 모자란 것이 없고 재료 전문가가 경화식을
 * 고를 수 있으면 누르자마자 시작한다. 모자라면 **그 칸만** 묻는다. 이미 한 번 돌린 시험에서는
 * 곧바로 시작하지 않고 창을 연다 — 몇 시간짜리 해석을 잘못 눌러 또 돌리지 않게.
 */

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { InverseBar, InverseStatus } from '@/modules/composite/InverseStatus'
import { POLL_MS, compositeApi, isActive, jobsText, lawNames } from '@/modules/composite/api'
import type { InverseReadiness, InverseRunDetail } from '@/modules/composite/api'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Button } from '@/shared/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/shared/components/ui/dialog'
import { Input } from '@/shared/components/ui/input'
import { Label } from '@/shared/components/ui/label'
import { useResource } from '@/shared/hooks/useResource'
import { axisLabel, formatScalar, fromDisplay } from '@/shared/units'

export interface InverseAction {
  ready: InverseReadiness | null
  run: InverseRunDetail | null
  busy: boolean
  error: Error | null
  open: boolean
  setOpen: (open: boolean) => void
  press: () => void
  start: (law: string | null, inputs: Record<string, number>) => void
  cancel: () => void
}

const asError = (caught: unknown): Error =>
  caught instanceof Error ? caught : new Error('처리하지 못했습니다.')

export function useInverseAction(
  testRunId: string,
  /** 굽힘시험인가. 아니면 묻지도 않는다. */
  enabled: boolean,
  /** 결과가 등록됐다 — 「결과」 탭의 건수를 다시 읽는다. */
  onRegistered?: () => void
): InverseAction {
  const readiness = useResource(
    () => (enabled ? compositeApi.readiness(testRunId) : Promise.resolve(null)),
    [testRunId, enabled]
  )
  const ready = readiness.data?.applies ? readiness.data : null
  const [run, setRun] = useState<InverseRunDetail | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [open, setOpen] = useState(false)

  const lastId = ready?.last_run_id ?? null
  useEffect(() => {
    // 방금 시작한 실행은 이미 들고 있다 — 비웠다 다시 읽으면 진행 띠가 깜빡인다.
    setRun((now) => (now && now.id === lastId ? now : null))
    if (!lastId) return
    let gone = false
    compositeApi
      .run(lastId)
      .then((found) => !gone && setRun(found))
      .catch((caught) => !gone && setError(asError(caught)))
    return () => {
      gone = true
    }
  }, [lastId])

  const watching = run && isActive(run) ? run.id : null
  useEffect(() => {
    if (!watching) return
    let gone = false
    const timer = setInterval(() => {
      compositeApi
        .run(watching)
        .then((next) => {
          if (gone) return
          setRun(next)
          setError(null)
          if (next.status === 'done') onRegistered?.()
        })
        .catch((caught) => !gone && setError(asError(caught)))
    }, POLL_MS)
    return () => {
      gone = true
      clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [watching])

  async function act(action: () => Promise<InverseRunDetail>, after?: () => void) {
    setBusy(true)
    setError(null)
    try {
      setRun(await action())
      after?.()
    } catch (caught) {
      setError(asError(caught))
    } finally {
      setBusy(false)
    }
  }

  const start = (law: string | null, inputs: Record<string, number>) =>
    void act(
      () =>
        compositeApi.start({
          test_run_id: testRunId,
          law: law as 'swift' | 'hs' | null,
          inputs,
        }),
      () => {
        setOpen(false)
        // 물어서 받은 값이 이 시험에 적혔다 — 다음에 창을 열면 채워져 있어야 한다.
        readiness.reload()
      }
    )

  function press() {
    if (!ready) return
    const complete =
      !ready.problem &&
      ready.suggested_laws.length > 0 &&
      ready.inputs.every((one) => one.value !== null)
    if (complete && !ready.last_run_id) start(null, {})
    else {
      setError(null)
      setOpen(true)
    }
  }

  return {
    ready,
    run,
    busy,
    error: error ?? readiness.error,
    open,
    setOpen,
    press,
    start,
    cancel: () => run && void act(() => compositeApi.cancel(run.id)),
  }
}

export function InverseButton({ action }: { action: InverseAction }) {
  if (!action.ready) return null
  const running = action.run !== null && isActive(action.run)
  return (
    <Button size="sm" onClick={action.press} disabled={action.busy || running}>
      {running ? '역공학 처리 중' : '역공학 처리'}
    </Button>
  )
}

export function InverseProgress({ action }: { action: InverseAction }) {
  const { ready, run, open } = action
  return (
    <>
      {!open && <ErrorNotice error={action.error} className="mb-3" />}
      {run && (
        <section aria-label="역공학 처리" className="mb-3 space-y-2 rounded-md border p-3 text-sm">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <b>역공학 처리</b>
            <InverseStatus run={run} />
            {isActive(run) && <span>해석 {jobsText(run)}</span>}
            <span>{lawNames(run.laws)}</span>
            <span className="ml-auto flex items-center gap-2">
              <Button size="sm" variant="ghost" asChild>
                <Link to={`/composite/inverse/${run.id}`}>자세히</Link>
              </Button>
              {run.can_cancel && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={action.cancel}
                  disabled={action.busy}
                >
                  취소
                </Button>
              )}
            </span>
          </div>
          {isActive(run) && <InverseBar run={run} />}
          <p>
            {isActive(run)
              ? '화면을 닫아도 계속됩니다. 끝나면 「결과」 탭에 탄소성 곡선이 등록됩니다.'
              : run.status === 'done'
                ? '「결과」 탭에 탄소성 곡선을 등록했습니다. 채택하면 카드에 쓰입니다.'
                : run.status === 'cancelled'
                  ? '멈췄습니다. 등록된 것은 없습니다.'
                  : (run.message ?? '끝까지 돌지 못했습니다.')}
          </p>
          {run.solver === 'mock' && (
            <p className="text-amber-700 dark:text-amber-400">
              가상 솔버로 돈 실행입니다. 나온 값은 재료의 값이 아닙니다.
            </p>
          )}
        </section>
      )}
      {ready && open && <InverseDialog action={action} ready={ready} />}
    </>
  )
}

const EXPERT = 'expert'

function InverseDialog({ action, ready }: { action: InverseAction; ready: InverseReadiness }) {
  const suggested = ready.suggested_laws.length > 0
  const [law, setLaw] = useState(suggested ? EXPERT : '')
  const [typed, setTyped] = useState<Record<string, string>>({})
  const missing = ready.inputs.filter((one) => one.value === null)
  const known = ready.inputs.filter((one) => one.value !== null)
  // 치수가 비어 있어 아직 판정하지 못했을 수 있다 — 채워 보내면 서버가 판정한다.
  const canAsk = suggested || missing.length > 0
  const choice = law || (canAsk ? EXPERT : '')

  const numbers = missing.map((one) => {
    const text = typed[one.key]?.trim() ?? ''
    const value = text === '' ? Number.NaN : Number(text)
    return { one, text, value }
  })
  const wrong = numbers.filter(({ text, value }) => text !== '' && !(value > 0))
  const blocked =
    ready.problem !== null || choice === '' || numbers.some(({ value }) => !(value > 0))

  function submit() {
    action.start(
      choice === EXPERT ? null : choice,
      Object.fromEntries(
        numbers.map(({ one, value }) => [
          one.key,
          fromDisplay(value, one.si_unit, one.dimension),
        ])
      )
    )
  }

  return (
    <Dialog open onOpenChange={action.setOpen}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>역공학 처리</DialogTitle>
          <DialogDescription>
            3점 굽힘 하중-처짐에 맞는 탄소성 곡선을 해석으로 찾습니다.
          </DialogDescription>
        </DialogHeader>
        <ErrorNotice error={action.error} />
        {ready.problem ? (
          <p role="alert" className="text-sm">
            {ready.problem}
          </p>
        ) : (
          <div className="space-y-4 text-sm">
            {missing.length > 0 && (
              <div className="space-y-3">
                <p>등록된 곳이 없는 값만 넣어 주세요.</p>
                {missing.map((one) => (
                  <div key={one.key} className="space-y-1.5">
                    <Label htmlFor={`inverse-${one.key}`}>
                      {axisLabel(one.label, one.si_unit, one.dimension)}
                    </Label>
                    <Input
                      id={`inverse-${one.key}`}
                      inputMode="decimal"
                      value={typed[one.key] ?? ''}
                      aria-invalid={wrong.some((bad) => bad.one.key === one.key)}
                      onChange={(event) =>
                        setTyped((now) => ({ ...now, [one.key]: event.target.value }))
                      }
                    />
                    <p className="text-muted-foreground text-xs">
                      {one.kept_in === 'test'
                        ? '이 시험에 저장되어 다음에는 묻지 않습니다.'
                        : '이 실행에만 씁니다.'}
                    </p>
                  </div>
                ))}
                {wrong.length > 0 && (
                  <p role="alert" className="text-destructive">
                    {wrong.map(({ one }) => one.label).join(' · ')}: 0보다 큰 숫자로 적어 주세요.
                  </p>
                )}
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="inverse-law">경화식</Label>
              <select
                id="inverse-law"
                className="border-input bg-background h-9 w-full rounded-md border px-3 text-sm"
                value={choice}
                onChange={(event) => setLaw(event.target.value)}
              >
                {!canAsk && <option value="">고르세요</option>}
                {canAsk && (
                  <option value={EXPERT}>
                    재료 전문가 판정
                    {suggested ? `: ${lawNames(ready.suggested_laws)}` : ''}
                  </option>
                )}
                {ready.laws.map((one) => (
                  <option key={one.key} value={one.key}>
                    {one.label} (해석 최대 {one.evaluations}번)
                  </option>
                ))}
              </select>
              {choice === EXPERT && ready.law_reasons.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5">
                  {ready.law_reasons.map((one) => (
                    <li key={one}>{one}</li>
                  ))}
                </ul>
              )}
              {!canAsk && <p>곡선으로 판정하지 못했습니다. 식을 직접 골라 주세요.</p>}
            </div>
            <details>
              <summary className="cursor-pointer">등록된 값 {known.length}개를 그대로 씁니다</summary>
              <dl className="mt-2 grid grid-cols-[auto_auto_1fr] gap-x-4 gap-y-1">
                {known.map((one) => (
                  <div key={one.key} className="contents">
                    <dt>{one.label}</dt>
                    <dd>{formatScalar(one.value ?? 0, one.si_unit, one.dimension)}</dd>
                    <dd>{one.source}</dd>
                  </div>
                ))}
              </dl>
            </details>
            {ready.simulated_solver && (
              <p className="text-amber-700 dark:text-amber-400">
                가상 솔버로 돕니다. 나온 값은 재료의 값이 아닙니다.
              </p>
            )}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => action.setOpen(false)}>
            닫기
          </Button>
          {!ready.problem && (
            <Button onClick={submit} disabled={blocked || action.busy}>
              시작
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
