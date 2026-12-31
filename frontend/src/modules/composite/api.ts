/**
 * 역공학 실행 API(ADR 0110).
 *
 * 시험의 「역공학 처리」 단추와 복합 물성의 진행 상태 화면이 같은 것을 부른다.
 */

import { api } from '@/shared/api/client'
import type { components } from '@/shared/api/schema'

export type InverseReadiness = components['schemas']['InverseReadinessOut']
export type InverseInput = components['schemas']['InverseInputOut']
export type InverseRun = components['schemas']['InverseRunOut']
export type InverseRunDetail = components['schemas']['InverseRunDetailOut']
export type InverseTrial = components['schemas']['InverseTrialOut']
type InverseRunPage = components['schemas']['Page_InverseRunOut_']
type InverseRunRequest = components['schemas']['InverseRunRequest']

const ROOT = '/composite/inverse-runs'

export const compositeApi = {
  readiness: (testRunId: string) =>
    api.get<InverseReadiness>(`${ROOT}/readiness?test_run_id=${testRunId}`),
  start: (body: InverseRunRequest) => api.post<InverseRunDetail>(ROOT, body),
  runs: (query: { status?: string; limit: number; offset: number }) => {
    const params = new URLSearchParams({
      limit: String(query.limit),
      offset: String(query.offset),
    })
    if (query.status) params.set('status', query.status)
    return api.get<InverseRunPage>(`${ROOT}?${params}`)
  },
  run: (id: string) => api.get<InverseRunDetail>(`${ROOT}/${id}`),
  cancel: (id: string) => api.post<InverseRunDetail>(`${ROOT}/${id}/cancel`),
}

export const isActive = (run: { status: string }): boolean =>
  run.status === 'queued' || run.status === 'running'

export const STATUS_LABEL: Record<string, string> = {
  queued: '대기',
  running: '해석 중',
  done: '완료',
  blocked: '기준 밖',
  failed: '실패',
  cancelled: '취소됨',
}

const LAW_LABEL: Record<string, string> = { swift: 'Swift', hs: 'Hockett-Sherby' }

export const lawLabel = (key: string): string => LAW_LABEL[key] ?? key
export const lawNames = (keys: readonly string[]): string => keys.map(lawLabel).join(' · ')

/** 해석 횟수. 상한이라 먼저 끝날 수 있다. */
export const jobsText = (run: InverseRun): string => `${run.jobs_done} / ${run.jobs_total}`

/** 진행 상태를 다시 묻는 간격. 해석 하나가 몇 분이라 더 잦을 까닭이 없다. */
export const POLL_MS = 5000
