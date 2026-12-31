/**
 * 역공학 실행과 추정값(ADR 0026 · 0110).
 *
 * 저장은 묶음 결과와 같은 표다 — 돌리기 · 메모 · 지우기는 `groupsApi` 를 그대로 쓰고, 여기에는
 * 역공학만의 조회를 둔다.
 */

import { api } from '@/shared/api/client'
import type { components } from '@/shared/api/schema'

export type InverseRow = components['schemas']['InverseRunRow']
export type InverseRun = components['schemas']['InverseRunOut']
export type InversePage = components['schemas']['InverseRunPage']
export type InverseFixed = components['schemas']['InverseFixedOut']
export type Procedure = components['schemas']['GroupingSpecOut']

export const compositeApi = {
  /** 돌릴 수 있는 절차. 이름 · 넣을 값 · 내는 값을 전부 서버가 준다. */
  procedures: () => api.get<Procedure[]>('/groups/kinds?place=inverse'),
  runs: (query: { limit: number; offset: number }) =>
    api.get<InversePage>(`/groups/inverse?limit=${query.limit}&offset=${query.offset}`),
  run: (id: string) => api.get<InverseRun>(`/groups/inverse/${id}`),
}

/** 시편 하나의 비교 — 서버가 `detail.members` 에 SI 로 남긴다. */
export interface ComparedMember {
  label: string
  rmse: number
  plastic_strain_max: number
  machine_compliance: number
  deflection: number[]
  force: number[]
  force_fitted: number[]
}

export function comparedMembers(run: InverseRun): ComparedMember[] {
  return (run.detail.members as ComparedMember[] | undefined) ?? []
}

export function plasticTable(run: InverseRun): { plastic_strain: number; true_stress: number }[] {
  return (run.detail.rows as { plastic_strain: number; true_stress: number }[] | undefined) ?? []
}
