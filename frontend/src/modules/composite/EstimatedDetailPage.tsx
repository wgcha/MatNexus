/**
 * 추정 물성 하나 — 소성 표 · 계수 · 가정 · 유효 범위, 그리고 카드 만들기.
 *
 * **시험이 답한 구간과 식이 답한 구간을 가른다.** 표를 1.0 까지 늘리면 선은 이어져 있어, 경계를 안
 * 그으면 어디까지가 근거 있는 값인지 알 수 없다.
 */

import { useState } from 'react'
import { FileDown } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

import { compositeApi, plasticTable } from '@/modules/composite/api'
import { percent, shown } from '@/modules/composite/format'
import { FixedTable, UnverifiedBadge } from '@/modules/composite/parts'
import { CardFromDialog } from '@/modules/fitting/CardFromDialog'
import { fittingApi } from '@/modules/fitting/api'
import { CurveChart } from '@/modules/tests/CurveChart'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { WarningList } from '@/shared/components/WarningList'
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
import { axisLabel, toDisplay } from '@/shared/units'

export default function EstimatedDetailPage() {
  const { runId = '' } = useParams()
  const { data, error, reload } = useResource(() => compositeApi.run(runId), [runId])
  const [asking, setAsking] = useState(false)

  const back = { to: '/composite/estimated', label: '추정 물성' }
  if (!data) {
    return (
      <div>
        <PageHeader title="추정 물성" back={back} />
        <ErrorNotice error={error} />
      </div>
    )
  }
  const rows = plasticTable(data)
  const measured = data.values.plastic_strain_max
  const extended = rows.length > 0 && rows[rows.length - 1].plastic_strain > measured * 1.0001

  return (
    <div className="space-y-6">
      <PageHeader
        title={data.material_name}
        back={back}
        created={data.created_at}
        description={
          <span className="inline-flex items-center gap-2">
            {data.label} <UnverifiedBadge reason={data.verification} />
          </span>
        }
        actions={
          <>
            <Button variant="outline" asChild>
              <Link to={`/composite/inverse/${data.id}`}>하중-처짐 비교 보기</Link>
            </Button>
            {data.makes_card && (
              <Button onClick={() => setAsking(true)}>
                <FileDown className="size-4" />
                카드 만들기
              </Button>
            )}
          </>
        }
      />
      <ErrorNotice error={error} />

      <dl className="grid gap-4 rounded-md border p-4 sm:grid-cols-4">
        {[
          ['탄성계수 E', shown(data.values.youngs_modulus_fit, 'Pa')],
          ['항복응력 (소성변형률 0.2%)', shown(data.values.yield_stress_fit, 'Pa')],
          ['유효 소성변형률', `0 ~ ${shown(measured, '1')}`],
          ['하중 오차', percent(data.values.force_rmse)],
        ].map(([label, value]) => (
          <div key={label}>
            <dt className="text-muted-foreground text-xs">{label}</dt>
            <dd className="text-lg font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>

      <WarningList items={data.warnings.map((message) => ({ message }))} />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section className="space-y-2">
          <h2 className="text-base font-semibold">소성 곡선</h2>
          <CurveChart
            points={rows.map((one) => [one.plastic_strain, toDisplay(one.true_stress, 'Pa')])}
            xLabel={axisLabel('진소성변형률', '1', 'strain')}
            yLabel={axisLabel('진응력', 'Pa')}
            marker={extended ? { x: measured, label: '시험이 이른 곳' } : undefined}
          />
          {extended && (
            <p className="text-muted-foreground text-xs">
              세로선 오른쪽은 시험이 아니라 식이 답한 값입니다.
            </p>
          )}
        </section>
        <section className="space-y-2">
          <h2 className="text-base font-semibold">소성 표</h2>
          <div className="max-h-80 overflow-y-auto rounded-md border">
            <Table aria-label="소성 표" className="text-sm">
              <TableHeader>
                <TableRow>
                  <TableHead>{axisLabel('진소성변형률', '1', 'strain')}</TableHead>
                  <TableHead>{axisLabel('진응력', 'Pa')}</TableHead>
                  <TableHead>근거</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((one) => (
                  <TableRow key={one.plastic_strain}>
                    <TableCell>{one.plastic_strain.toPrecision(4)}</TableCell>
                    <TableCell>{toDisplay(one.true_stress, 'Pa').toPrecision(5)}</TableCell>
                    <TableCell>
                      {one.plastic_strain <= measured * 1.0001 ? '시험 구간' : '식으로 늘림'}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-2">
          <h2 className="text-base font-semibold">추정값</h2>
          <Table aria-label="추정값" className="text-sm">
            <TableHeader>
              <TableRow>
                <TableHead>항목</TableHead>
                <TableHead>값</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.makes_values
                .filter((one) => data.values[one.key] != null)
                .map((one) => (
                  <TableRow key={one.key}>
                    <TableCell title={one.key}>{one.label}</TableCell>
                    <TableCell>{shown(data.values[one.key], one.si_unit)}</TableCell>
                  </TableRow>
                ))}
            </TableBody>
          </Table>
        </section>
        <div className="space-y-6">
          <section className="space-y-2">
            <h2 className="text-base font-semibold">고정한 값</h2>
            <FixedTable rows={data.fixed} />
          </section>
          <section className="space-y-2">
            <h2 className="text-base font-semibold">이 값으로 만든 카드</h2>
            {data.cards.length === 0 ? (
              <p className="text-muted-foreground text-sm">아직 없습니다.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {data.cards.map((one) => (
                  <li key={one.id}>
                    <Link to={`/materials/${data.material_id}?tab=cards`} className="underline">
                      {one.label}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      {asking && (
        <CardFromDialog
          materialId={data.material_id}
          title="추정 물성으로 카드 만들기"
          description="탄성계수와 소성 표가 카드에 실립니다. 추정값이라는 것과 「검증 전」 이 카드에도 적힙니다. 푸아송비와 밀도는 재료에서 가져옵니다."
          preview={
            <ul className="space-y-0.5">
              <li>탄성계수 E: {shown(data.values.youngs_modulus_fit, 'Pa')}</li>
              <li>
                소성 표 {rows.length}점 (시험이 이른 소성변형률 {shown(measured, '1')})
              </li>
            </ul>
          }
          suggestedLabel={`${data.label} 추정`}
          existingDrafts={data.cards.length}
          onSubmit={(values) =>
            fittingApi.createCardFromGroup({ group_result_id: data.id, ...values })
          }
          onClose={() => setAsking(false)}
          onDone={() => {
            setAsking(false)
            reload()
          }}
        />
      )}
    </div>
  )
}
