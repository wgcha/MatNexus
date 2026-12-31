/**
 * 역공학 실행 하나 — **잰 하중-처짐과 해석한 것이 얼마나 맞나**(ADR 0110).
 *
 * 기준 밖으로 끝나 등록하지 않은 실행도 비교는 여기서 본다. 어디가 어긋났는지를 알아야 치수나
 * 처짐 측정을 의심할 수 있다.
 */

import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { InverseBar, InverseStatus } from '@/modules/composite/InverseStatus'
import { POLL_MS, compositeApi, isActive, jobsText, lawLabel, lawNames } from '@/modules/composite/api'
import type { InverseTrial } from '@/modules/composite/api'
import { CurveChart } from '@/modules/tests/CurveChart'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'
import { axisLabel, formatScalar, toDisplay } from '@/shared/units'

const METRIC_LABEL: Record<string, string> = { stiffness: '강성', max_load: '최대 하중' }

type Curve = { x: number[]; y: number[] }

const points = (curve: Curve, x: string, y: string, dimension?: string): [number, number][] =>
  curve.x.map((value, index) => [
    toDisplay(value, x),
    toDisplay(curve.y[index], y, dimension),
  ])

export default function InverseRunPage() {
  const { runId = '' } = useParams()
  const { data, error, reload } = useResource(() => compositeApi.run(runId), [runId])
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)
  const moving = data !== null && isActive(data)
  useEffect(() => {
    if (!moving) return
    const timer = setInterval(reload, POLL_MS)
    return () => clearInterval(timer)
  }, [moving, reload])

  async function cancel() {
    setBusy(true)
    setFailed(null)
    try {
      await compositeApi.cancel(runId)
      reload()
    } catch (caught) {
      setFailed(caught instanceof Error ? caught : new Error('취소하지 못했습니다.'))
    } finally {
      setBusy(false)
    }
  }

  const back = { to: '/composite/inverse', label: '역공학 실행' }
  if (!data) {
    return (
      <div>
        <PageHeader title="역공학 실행" back={back} />
        <ErrorNotice error={error} />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={data.material_name}
        back={back}
        created={data.created_at}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            3점 굽힘 ·{' '}
            <Link to={`/test-runs/${data.test_run_id}`} className="underline">
              {data.test_name}
            </Link>
            <InverseStatus run={data} />
          </span>
        }
        actions={
          data.can_cancel && (
            <Button variant="outline" disabled={busy} onClick={() => void cancel()}>
              취소
            </Button>
          )
        }
      />
      <ErrorNotice error={failed ?? error} />

      <section className="max-w-3xl space-y-2 text-sm">
        {moving && (
          <>
            <p>해석 {jobsText(data)}</p>
            <InverseBar run={data} />
          </>
        )}
        {data.message && <p>{data.message}</p>}
        {data.status === 'done' && (
          <p>
            탄소성 곡선을 이 시험의 「결과」 탭에 등록했습니다. 채택하면 카드에 쓰입니다. 실제
            LS-DYNA 로 정확도를 확인한 기록은 아직 없습니다.
          </p>
        )}
        {data.solver === 'mock' && (
          <p className="text-amber-700 dark:text-amber-400">
            가상 솔버로 돈 결과입니다. 재료의 값이 아닙니다.
          </p>
        )}
        <p>
          <b>경화식</b> {lawNames(data.laws)} (
          {data.law_source === 'expert' ? '재료 전문가 판정' : '직접 선택'})
        </p>
        {data.law_source === 'expert' && (
          <ul className="list-disc space-y-0.5 pl-5">
            {data.law_reasons.map((one) => (
              <li key={one}>{one}</li>
            ))}
          </ul>
        )}
      </section>

      {data.trials.map((one) => (
        <Trial key={one.law} trial={one} />
      ))}

      <section className="max-w-3xl space-y-2">
        <h2 className="text-base font-semibold">해석에 넣은 값</h2>
        <Table aria-label="해석에 넣은 값" className="text-sm">
          <TableHeader>
            <TableRow>
              <TableHead>항목</TableHead>
              <TableHead>값</TableHead>
              <TableHead>출처</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.inputs.map((one) => (
              <TableRow key={one.key}>
                <TableCell>{one.label}</TableCell>
                <TableCell>
                  {one.value === null
                    ? '없음'
                    : formatScalar(one.value, one.si_unit, one.dimension)}
                </TableCell>
                <TableCell>{one.source ?? '없음'}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {data.engine_version && (
          <p className="text-muted-foreground text-xs">
            계산: matfit {data.engine_version} ({data.engine_commit?.slice(0, 7)})
          </p>
        )}
      </section>
    </div>
  )
}

function Trial({ trial }: { trial: InverseTrial }) {
  return (
    <section className="space-y-3">
      <h2 className="text-base font-semibold">{lawLabel(trial.law)}</h2>
      {trial.message && trial.status !== 'passed' && <p className="text-sm">{trial.message}</p>}
      <div className="grid gap-6 xl:grid-cols-2">
        {trial.simulated.x.length > 0 && (
          <figure className="min-w-0 space-y-1">
            <figcaption className="text-sm font-medium">하중-처짐 비교</figcaption>
            <CurveChart
              points={points(trial.measured, 'm', 'N')}
              pointsLabel="시험"
              overlay={{ points: points(trial.simulated, 'm', 'N'), label: '해석' }}
              xLabel={axisLabel('처짐', 'm')}
              yLabel={axisLabel('하중', 'N')}
            />
          </figure>
        )}
        {trial.hardening.x.length > 0 && (
          <figure className="min-w-0 space-y-1">
            <figcaption className="text-sm font-medium">
              탄소성 곡선
              {trial.tested_strain !== null &&
                ` (시험이 겪은 변형률은 ${(trial.tested_strain * 100).toPrecision(2)} % 까지)`}
            </figcaption>
            <CurveChart
              points={points(trial.hardening, '1', 'Pa', 'stress')}
              pointsLabel={lawLabel(trial.law)}
              xLabel="진소성변형률"
              yLabel={axisLabel('진응력', 'Pa', 'stress')}
            />
          </figure>
        )}
      </div>
      <div className="grid gap-6 xl:grid-cols-2">
        {trial.metrics.length > 0 && (
          <Table aria-label={`${lawLabel(trial.law)} 오차`} className="text-sm">
            <TableHeader>
              <TableRow>
                <TableHead>비교</TableHead>
                <TableHead>시험</TableHead>
                <TableHead>해석</TableHead>
                <TableHead>오차</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {trial.metrics.map((one) => (
                <TableRow key={one.name}>
                  <TableCell>{METRIC_LABEL[one.name] ?? one.name}</TableCell>
                  <TableCell>{formatScalar(one.observed, one.si_unit)}</TableCell>
                  <TableCell>
                    {one.simulated === null ? '없음' : formatScalar(one.simulated, one.si_unit)}
                  </TableCell>
                  <TableCell>
                    {one.error_pct === null ? '없음' : `${one.error_pct.toFixed(1)} %`}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {trial.coefficients.length > 0 && (
          <Table aria-label={`${lawLabel(trial.law)} 계수`} className="text-sm">
            <TableHeader>
              <TableRow>
                <TableHead>계수</TableHead>
                <TableHead>값</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {trial.coefficients.map((one) => (
                <TableRow key={one.key}>
                  <TableCell>{one.label}</TableCell>
                  <TableCell>{formatScalar(one.value, one.si_unit, one.dimension)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </section>
  )
}
