/**
 * 재료 → 사용목적 → 시험데이터 → 솔버 → 카드. **고른 것이 전부 주소에 있다** — 링크 하나로 같은 자리를
 * 동료에게 보내고, 뒤로가기가 한 단계 뒤로 간다.
 */

import { useSearchParams } from 'react-router-dom'

export const STEPS = ['material', 'purpose', 'data', 'solver', 'card'] as const
export type Step = (typeof STEPS)[number]

export const STEP_LABELS: Record<Step, string> = {
  material: '재료',
  purpose: '사용목적',
  data: '시험데이터',
  solver: '솔버',
  card: '카드',
}

export interface Flow {
  step: Step
  q: string
  /** 「찾아가기」 트리에서 들어간 자리 — `['class', 계열, 분류]` · `['product', 제품, 부품]`. 뒤는 비울 수 있다. */
  at: string[]
  materials: string[]
  multi: boolean
  purpose: string
  /** 시험데이터를 골라 만든 카드(ADR 0103). 여기 없는 재료는 기존 카드를 쓴다. */
  cards: string[]
  solver: string
  /** 이 재료 **대신** 보고 있다 — 다른 재료의 카드임을 화면이 계속 말한다. 없으면 빈 글자. */
  instead: string
}

export function readFlow(params: URLSearchParams): Flow {
  const materials = [...new Set((params.get('m') ?? '').split(',').filter(Boolean))]
  const purpose = params.get('purpose') ?? ''
  const solver = params.get('solver') ?? ''
  const asked = STEPS.find((one) => one === params.get('step')) ?? 'material'
  // **앞 단계가 비었으면 거기로 돌아간다** — 손으로 고친 주소나 지워진 재료에서 빈 화면이
  // 서지 않게. 시험데이터는 안 골라도 되므로(기존 카드가 나간다) 붙잡지 않는다.
  const furthest: Step =
    materials.length === 0 ? 'material' : !purpose ? 'purpose' : !solver ? 'solver' : 'card'
  return {
    step: STEPS.indexOf(asked) > STEPS.indexOf(furthest) ? furthest : asked,
    q: params.get('q') ?? '',
    at: params.getAll('at').slice(0, 3),
    materials,
    multi: params.get('multi') === '1' || materials.length > 1,
    purpose,
    cards: [...new Set((params.get('cards') ?? '').split(',').filter(Boolean))],
    solver,
    instead: params.get('instead') ?? '',
  }
}

export function flowParams(flow: Partial<Flow>): URLSearchParams {
  const params = new URLSearchParams()
  if (flow.step && flow.step !== 'material') params.set('step', flow.step)
  if (flow.q) params.set('q', flow.q)
  for (const one of flow.at ?? []) params.append('at', one)
  if (flow.multi) params.set('multi', '1')
  if (flow.materials?.length) params.set('m', flow.materials.join(','))
  if (flow.purpose) params.set('purpose', flow.purpose)
  if (flow.cards?.length) params.set('cards', flow.cards.join(','))
  if (flow.solver) params.set('solver', flow.solver)
  if (flow.instead) params.set('instead', flow.instead)
  return params
}

/** 카드 받기 화면의 주소. */
export function flowHref(flow: Partial<Flow>): string {
  return `/easy/cards?${flowParams(flow).toString()}`
}

/** 같은 선택으로 요청서를 채운 주소. */
export function requestHref(flow: Pick<Partial<Flow>, 'materials' | 'purpose' | 'solver'>): string {
  const { materials, purpose, solver } = flow
  return `/easy/requests/new?${flowParams({ materials, purpose, solver }).toString()}`
}

export function useFlow() {
  const [params, setParams] = useSearchParams()
  const flow = readFlow(params)
  const go = (change: Partial<Flow>, replace = false) =>
    setParams(
      // 재료를 다시 고르면 「대신」 도 끝난다.
      (now) => flowParams({ ...readFlow(now), ...(change.materials && { instead: '' }), ...change }),
      { replace }
    )
  return { flow, go }
}
