/** 물성카드 받기 — 재료 → 사용목적 → 시험데이터 → 솔버 → 카드(ADR 0097 · 0103). */

import { useLayoutEffect, useRef, useState } from 'react'
import { useNavigationType } from 'react-router-dom'

import { CardStep } from '@/modules/easy/CardStep'
import { DataStep } from '@/modules/easy/DataStep'
import { DeckStep } from '@/modules/easy/DeckStep'
import { MaterialStep } from '@/modules/easy/MaterialStep'
import { PurposeStep } from '@/modules/easy/PurposeStep'
import { SolverStep } from '@/modules/easy/SolverStep'
import { easyApi } from '@/modules/easy/api'
import type { MaterialPurposes } from '@/modules/easy/api'
import type { Flow } from '@/modules/easy/flow'
import { useFlow } from '@/modules/easy/flow'
import { forgetLists } from '@/modules/easy/materialList'
import { PathBar } from '@/modules/easy/parts'
import { materialsApi } from '@/modules/materials/api'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Button } from '@/shared/components/ui/button'
import { Skeleton } from '@/shared/components/ui/skeleton'
import { useResource } from '@/shared/hooks/useResource'

/** 재료마다 시험데이터를 골라 만들어 둔 카드. */
const chosenCards = (rows: MaterialPurposes[]) => rows.flatMap((one) => one.chosen?.card_id ?? [])

export default function EasyCardsPage() {
  // 메뉴나 링크로 새로 열면 재료 목록은 처음부터. 뒤로가기로 돌아온 것이면 보던 자리를 지킨다.
  const arrived = useNavigationType()
  useState(() => {
    if (arrived !== 'POP') forgetLists()
  })
  const top = useRef<HTMLDivElement>(null)
  const { flow, go: move } = useFlow()
  // 재료 목록을 한참 내린 채 고르면 다음 단계가 아래쪽부터 보인다. 재료 단계의 자리는 목록이 정한다.
  useLayoutEffect(() => {
    const main = top.current?.closest('main')
    if (main && flow.step !== 'material') main.scrollTop = 0
  }, [flow.step])
  const purposes = useResource(() => easyApi.purposes(), [])
  const asked = `${flow.materials.join()}|${flow.cards.join()}`
  const states = useResource(
    () => easyApi.readiness(flow.materials, flow.cards).then((rows) => ({ asked, rows })),
    [asked]
  )
  const settled = states.data?.asked === asked

  const byId = new Map((states.data?.rows ?? []).map((one) => [one.material_id, one]))
  // 고르는 도중에는 앞서 받은 답이 남아 있다 — 지금 고른 것만 보인다.
  const rows = flow.materials.flatMap((id) => byId.get(id) ?? [])
  const purpose = purposes.data?.find((one) => one.key === flow.purpose)
  const solver = purpose?.solvers.find((one) => one.key === flow.solver)
  // 대체 재료를 보는 동안 — 원래 재료의 이름. 못 읽어도 화면은 선다.
  const original = useResource(
    () => (flow.instead ? materialsApi.get(flow.instead) : Promise.resolve(null)),
    [flow.instead]
  )
  const gone = settled && !states.error ? flow.materials.length - rows.length : 0
  const chosen = rows.filter((one) => one.chosen)
  const unusable = settled && gone === 0 ? flow.cards.length - chosen.length : 0

  // 재료가 바뀌면 빠진 재료의 카드도 놓는다. 남은 재료의 선택은 지킨다.
  const go = (change: Partial<Flow>, replace?: boolean) =>
    move(
      change.materials && !change.cards
        ? { ...change, cards: chosenCards(rows.filter((one) => change.materials!.includes(one.material_id))) }
        : change,
      replace
    )

  const body = () => {
    if (!purposes.data) return purposes.error ? null : <Skeleton className="h-64 w-full" />
    if (flow.step === 'material')
      return <MaterialStep flow={flow} purposes={purposes.data} chosen={rows} go={go} />
    if (rows.length === 0)
      return states.error ? null : !settled ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <EmptyState
          title="재료를 찾을 수 없습니다"
          hint="지워졌거나 볼 수 없는 재료입니다."
          action={<Button onClick={() => go({ step: 'material', materials: [] })}>다시 고르기</Button>}
        />
      )
    if (flow.step === 'purpose' || !purpose)
      return <PurposeStep flow={flow} purposes={purposes.data} rows={rows} go={go} />
    if (flow.step === 'data')
      return (
        <DataStep key={purpose.key} flow={flow} purpose={purpose} rows={rows} settled={settled} go={go} />
      )
    // 방금 고른 시험데이터의 답이 오기 전에는 앞서 고른 카드의 상태가 남아 있다.
    if (!settled && (flow.step === 'solver' || flow.materials.length === 1))
      return <Skeleton className="h-64 w-full" />
    if (flow.step === 'solver' || !solver)
      return <SolverStep flow={flow} purpose={purpose} rows={rows} go={go} />
    // 한 재료를 바꾸면 새 것을 읽는 동안 줄이 하나로 준다 — 그때 화면이 갈리면 적어 둔 MID 가 날아간다.
    return rows.length > 1 || (!settled && flow.materials.length > 1) ? (
      <DeckStep flow={flow} rows={rows} purpose={purpose} go={go} />
    ) : (
      <CardStep key={rows[0].material_id} flow={flow} row={rows[0]} purpose={purpose} go={go} />
    )
  }

  return (
    <div ref={top}>
      <h1 className="sr-only">물성카드 받기</h1>
      <PathBar
        flow={flow}
        chosen={{
          material:
            rows.length > 1 ? `${rows.length}종` : rows.length === 1 ? rows[0].material_name : undefined,
          purpose: purpose?.label,
          data:
            chosen.length === 0
              ? '기존 카드'
              : flow.materials.length === 1
                ? chosen[0].chosen?.label
                : `${chosen.length}종 골라 만듦`,
          solver: solver?.label,
        }}
        onStep={(step) => go({ step })}
      />
      <ErrorNotice error={purposes.error ?? states.error} className="mb-4" />
      {gone > 0 && rows.length > 0 && (
        <p className="mb-4 text-sm">고른 재료 {gone}종은 지워졌거나 볼 수 없어 뺐습니다.</p>
      )}
      {unusable > 0 && (
        <p role="note" className="mb-4 text-sm">
          고른 시험데이터 카드 {unusable}개를 쓸 수 없어(지워졌거나 사용 중지) 기존 카드로 보고 있습니다.
        </p>
      )}
      {flow.instead && flow.step === 'card' && rows.length === 1 && (
        <div
          role="note"
          className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100"
        >
          <span>
            {original.data?.record_name ?? '고른 재료'} 대신 {rows[0].material_name} 의 카드를 보고
            있습니다. 다른 재료의 물성입니다.
          </span>
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            onClick={() => go({ materials: [flow.instead] })}
          >
            원래 재료로
          </Button>
        </div>
      )}
      {body()}
    </div>
  )
}
