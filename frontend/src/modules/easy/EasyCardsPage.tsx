/** 물성카드 받기 — 재료 → 사용목적 → 솔버 → 카드(ADR 0097). */

import { CardStep } from '@/modules/easy/CardStep'
import { DeckStep } from '@/modules/easy/DeckStep'
import { MaterialStep } from '@/modules/easy/MaterialStep'
import { PurposeStep } from '@/modules/easy/PurposeStep'
import { SolverStep } from '@/modules/easy/SolverStep'
import { easyApi } from '@/modules/easy/api'
import { useFlow } from '@/modules/easy/flow'
import { PathBar } from '@/modules/easy/parts'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Button } from '@/shared/components/ui/button'
import { Skeleton } from '@/shared/components/ui/skeleton'
import { useResource } from '@/shared/hooks/useResource'

export default function EasyCardsPage() {
  const { flow, go } = useFlow()
  const purposes = useResource(() => easyApi.purposes(), [])
  const states = useResource(() => easyApi.readiness(flow.materials), [flow.materials.join()])

  const byId = new Map((states.data ?? []).map((one) => [one.material_id, one]))
  // 고르는 도중에는 앞서 받은 답이 남아 있다 — 지금 고른 것만 보인다.
  const rows = flow.materials.flatMap((id) => byId.get(id) ?? [])
  const purpose = purposes.data?.find((one) => one.key === flow.purpose)
  const solver = purpose?.solvers.find((one) => one.key === flow.solver)
  const gone = !states.loading && !states.error ? flow.materials.length - rows.length : 0

  const body = () => {
    if (!purposes.data) return purposes.error ? null : <Skeleton className="h-64 w-full" />
    if (flow.step === 'material')
      return <MaterialStep flow={flow} purposes={purposes.data} chosen={rows} go={go} />
    if (rows.length === 0)
      return states.loading ? (
        <Skeleton className="h-64 w-full" />
      ) : states.error ? null : (
        <EmptyState
          title="재료를 찾을 수 없습니다"
          hint="지워졌거나 볼 수 없는 재료입니다."
          action={<Button onClick={() => go({ step: 'material', materials: [] })}>다시 고르기</Button>}
        />
      )
    if (flow.step === 'purpose' || !purpose)
      return <PurposeStep flow={flow} purposes={purposes.data} rows={rows} go={go} />
    if (flow.step === 'solver' || !solver)
      return <SolverStep flow={flow} purpose={purpose} rows={rows} go={go} />
    return rows.length > 1 ? (
      <DeckStep flow={flow} rows={rows} purpose={purpose} />
    ) : (
      <CardStep key={rows[0].material_id} flow={flow} row={rows[0]} purpose={purpose} />
    )
  }

  return (
    <div>
      <h1 className="sr-only">물성카드 받기</h1>
      <PathBar
        flow={flow}
        chosen={{
          material:
            rows.length > 1 ? `${rows.length}종` : rows.length === 1 ? rows[0].material_name : undefined,
          purpose: purpose?.label,
          solver: solver?.label,
        }}
        onStep={(step) => go({ step })}
      />
      <ErrorNotice error={purposes.error ?? states.error} className="mb-4" />
      {gone > 0 && rows.length > 0 && (
        <p className="mb-4 text-sm">고른 재료 {gone}종은 지워졌거나 볼 수 없어 뺐습니다.</p>
      )}
      {body()}
    </div>
  )
}
