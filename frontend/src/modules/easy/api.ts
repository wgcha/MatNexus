/**
 * 일반 모드의 API — **조립만 한다**(ADR 0097).
 *
 * 재료 · 카드 · 의뢰는 각 모듈의 것을 그대로 부른다. 여기 있는 것은 목적으로 묶어 보는
 * 셋(목적 표 · 목적별 준비 상태 · 제품 트리)과, 여러 재료를 한 파일로 받는 덱뿐이다.
 */

import { api, downloadFile } from '@/shared/api/client'
import type { components } from '@/shared/api/schema'
import type { UnitSystem } from '@/shared/api/unitSystems'
import { filename } from '@/modules/fitting/api'
import type { ExportFormat, PropertyCard } from '@/modules/fitting/api'

export type Purpose = components['schemas']['PurposeOut']
export type MaterialPurposes = components['schemas']['MaterialPurposesOut']
export type PurposeState = components['schemas']['PurposeStateOut']
export type SolverState = components['schemas']['PurposeSolverStateOut']
export type FormatState = components['schemas']['PurposeFormatOut']
export type PartTree = components['schemas']['PartTreeOut']
export type CardLineage = components['schemas']['CardLineageOut']
export type Deck = components['schemas']['BomDeckOut']
export type DeckRow = components['schemas']['BomDeckRowIn']
export type Substitutes = components['schemas']['SubstitutesOut']
export type TestData = components['schemas']['TestDataOut']
export type TestDataPick = components['schemas']['TestDataCardIn']
export type State = 'ready' | 'basic' | 'data' | 'none'

/** 서버가 한 번에 받는 재료 수(`PurposeReadinessRequest`). 부품표 덱의 줄 수와도 같다. */
export const MATERIAL_LIMIT = 200

export const easyApi = {
  /** `addons` — 구조 재료에 덧붙이는 카드의 목적(피로 · 내구)까지. 플러그인은 이것을 안 보낸다. */
  purposes: () => api.get<Purpose[]>('/fitting/purposes?addons=true'),
  /** `cards` — 시험데이터를 골라 만든 카드. 그 재료는 그 카드로만 대어 본다. */
  readiness: (ids: string[], cards: string[] = []) =>
    ids.length === 0
      ? Promise.resolve([] as MaterialPurposes[])
      : api.post<MaterialPurposes[]>('/fitting/purpose-readiness', {
          material_ids: ids.slice(0, MATERIAL_LIMIT),
          card_ids: cards.slice(0, MATERIAL_LIMIT),
          addons: true,
        }),
  testData: (materialId: string, purpose: string) =>
    api.get<TestData>(
      `/fitting/test-data?${new URLSearchParams({ material_id: materialId, purpose }).toString()}`
    ),
  /** 고른 시험으로 초안 카드를 만든다. 같은 선택의 카드가 있으면 그것이 온다. */
  cardFromTests: (pick: TestDataPick) => api.post<PropertyCard>('/fitting/test-data/card', pick),
  /** 이 목적 · 솔버의 카드가 있고 물성이 가까운 재료. */
  substitutes: (materialId: string, purpose: string, solver: string) =>
    api.get<Substitutes>(
      `/fitting/substitutes?${new URLSearchParams({ material_id: materialId, purpose, solver }).toString()}`
    ),
  partTree: () => api.get<PartTree>('/materials/parts/tree'),
  lineage: (cardId: string) => api.get<CardLineage>(`/fitting/cards/${cardId}/lineage`),
  /** 여러 재료를 한 파일로 — 고급의 「BOM 혼합 덱」 과 같은 엔드포인트다. */
  deck: (rows: DeckRow[], format: string, units: string | null) =>
    api.post<Deck>('/fitting/decks/bom', { rows, format, units }),
  /** `fittingApi.download` 와 같되 재료 번호(MID)를 함께 정한다. */
  downloadCard: (
    cardId: string,
    format: ExportFormat,
    label: string,
    system: UnitSystem,
    mid: number | null
  ) =>
    downloadFile(
      `/fitting/cards/${cardId}/export?format=${format.key}&units=${system.key}` +
        (mid === null ? '' : `&mid=${mid}`),
      `${filename(label)}_${format.fixed_units ?? system.key}.${format.extension}`
    ),
}

/** 서버가 글자로 준 파일을 저장한다. */
export function saveText(text: string, name: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.click()
  // 곧바로 풀면 저장이 시작되기 전에 사라지는 브라우저가 있다(`downloadFile` 과 같다).
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

export function stateFor(
  row: MaterialPurposes | undefined,
  purpose: string,
  solver?: string
): PurposeState | SolverState | undefined {
  const found = row?.purposes.find((one) => one.key === purpose)
  return solver ? found?.solvers.find((one) => one.key === solver) : found
}

/** 이 솔버에서 실제로 받을 형식 — 목적에 맞는 것(`full`) 먼저, 없으면 기본(`basic`). */
export function pickFormat(state: SolverState | undefined): FormatState | undefined {
  const ready = (state?.formats ?? []).filter((one) => one.ready && one.card_id)
  return ready.find((one) => one.level === 'full') ?? ready[0]
}

/**
 * 모자란 물성 — 이 재료에 만들 형식(`wanted`)의 것. 고르는 일은 서버가 한다: 모자란 수만 세면
 * 카드 없는 강판이 초탄성을 요청하고(블록이 하나뿐이다), 화면은 재료 계열의 규칙을 모른다.
 */
export function shortfall(state: SolverState | undefined): FormatState['missing'] {
  return state?.formats.find((one) => one.key === state.wanted)?.missing ?? []
}
