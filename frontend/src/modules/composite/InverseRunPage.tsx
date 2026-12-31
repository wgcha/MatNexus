/**
 * 역공학 실행 하나 — **잰 하중-처짐과 계산한 것이 얼마나 맞나**(ADR 0110).
 *
 * 추정값을 쓰기 전에 보는 자리다. 그래서 숫자보다 비교 곡선이 먼저다 — 오차가 작아도 항복 근처만
 * 어긋나 있을 수 있다. 추정값과 카드는 「추정 물성」 에 있다.
 */

import { useState } from 'react'
import { Trash2 } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { comparedMembers, compositeApi } from '@/modules/composite/api'
import { percent, shown } from '@/modules/composite/format'
import { FixedTable, LayerTable, UnverifiedBadge } from '@/modules/composite/parts'
import { groupsApi } from '@/modules/materials/api.groups'
import { CurveChart } from '@/modules/tests/CurveChart'
import { ConfirmDialog } from '@/shared/components/ConfirmDialog'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { WarningList } from '@/shared/components/WarningList'
import { Button } from '@/shared/components/ui/button'
import { Input } from '@/shared/components/ui/input'
import { Label } from '@/shared/components/ui/label'
import { useResource } from '@/shared/hooks/useResource'
import { axisLabel, toDisplay } from '@/shared/units'

export default function InverseRunPage() {
  const { runId = '' } = useParams()
  const navigate = useNavigate()
  const { data, error, reload } = useResource(() => compositeApi.run(runId), [runId])
  const [note, setNote] = useState<string | null>(null)
  const [removing, setRemoving] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<Error | null>(null)

  async function act(action: () => Promise<unknown>, after: () => void) {
    setBusy(true)
    setFailed(null)
    try {
      await action()
      after()
    } catch (caught) {
      setFailed(caught instanceof Error ? caught : new Error('처리하지 못했습니다.'))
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
  const canEdit = data.access?.can_edit ?? false
  const members = comparedMembers(data)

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
            {canEdit && (
              <Button variant="ghost" disabled={busy} onClick={() => setRemoving(true)}>
                <Trash2 className="size-4" />
                삭제
              </Button>
            )}
            <Button asChild>
              <Link to={`/composite/estimated/${data.id}`}>추정 물성 보기</Link>
            </Button>
          </>
        }
      />
      <ErrorNotice error={failed ?? error} />
      <WarningList items={data.warnings.map((message) => ({ message }))} />

      <section className="space-y-3">
        <h2 className="text-base font-semibold">
          하중-처짐 비교 (전체 하중 오차 {percent(data.values.force_rmse)})
        </h2>
        <div className={members.length > 1 ? 'grid gap-6 xl:grid-cols-2' : 'max-w-4xl'}>
          {members.map((one, index) => (
            <figure key={`${index}-${one.label}`} className="space-y-1">
              <figcaption className="text-sm">
                <span className="font-medium">{one.label}</span> · 하중 오차 {percent(one.rmse)} ·
                바깥 면 소성변형률 {shown(one.plastic_strain_max, '1')}까지
                {one.machine_compliance > 0 &&
                  ` · 뺀 장비 처짐 ${shown(one.machine_compliance * Math.max(...one.force), 'm')}`}
              </figcaption>
              <CurveChart
                points={one.deflection.map((x, i) => [
                  toDisplay(x, 'm'),
                  toDisplay(one.force_fitted[i], 'N'),
                ])}
                pointsLabel="계산"
                dots={[
                  {
                    label: '시험',
                    points: one.deflection.map((x, i) => [
                      toDisplay(x, 'm'),
                      toDisplay(one.force[i], 'N'),
                    ]),
                  },
                ]}
                xLabel={axisLabel('처짐', 'm')}
                yLabel={axisLabel('하중', 'N')}
              />
            </figure>
          ))}
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-2">
          <h2 className="text-base font-semibold">구성</h2>
          <LayerTable layers={data.layers} />
        </section>
        <section className="space-y-2">
          <h2 className="text-base font-semibold">고정한 값</h2>
          <FixedTable rows={data.fixed} />
        </section>
      </div>

      <section className="max-w-xl space-y-1.5">
        <Label htmlFor="inverse-note">메모</Label>
        <div className="flex gap-2">
          <Input
            id="inverse-note"
            value={note ?? data.note ?? ''}
            maxLength={500}
            disabled={!canEdit}
            onChange={(event) => setNote(event.target.value)}
          />
          {canEdit && (
            <Button
              variant="outline"
              disabled={busy || note === null || note === (data.note ?? '')}
              onClick={() =>
                void act(
                  () => groupsApi.updateNote(data.id, (note ?? '').trim() || null),
                  () => {
                    setNote(null)
                    reload()
                  }
                )
              }
            >
              저장
            </Button>
          )}
        </div>
      </section>

      <ConfirmDialog
        open={removing}
        title="이 실행을 지울까요?"
        body={
          <>
            <b>{data.material_name}</b> · 시험 {data.test_count}건의 역공학 결과와 추정값이 사라집니다.
            이 결과로 만든 카드가 있으면 지울 수 없습니다.
          </>
        }
        busy={busy}
        onConfirm={() => {
          setRemoving(false)
          void act(
            () => groupsApi.remove(data.id),
            () => navigate('/composite/inverse')
          )
        }}
        onClose={() => setRemoving(false)}
      />
    </div>
  )
}
