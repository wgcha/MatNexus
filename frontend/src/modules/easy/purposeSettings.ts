/** 사용목적과 카드 분류를 고치는 API(ADR 0108). 고칠 때마다 전체가 온다. */

import { api } from '@/shared/api/client'
import type { components } from '@/shared/api/schema'

export type PurposeSettings = components['schemas']['PurposeSettingsOut']
export type PurposeSetting = components['schemas']['PurposeSettingOut']
export type PurposeFields = components['schemas']['PurposeIn']
export type FormatSetting = components['schemas']['PurposeSettingFormatOut']
export type Level = 'full' | 'basic' | 'off'

const ROOT = '/fitting/purpose-settings'

export const purposeSettingsApi = {
  read: () => api.get<PurposeSettings>(ROOT),
  add: (body: PurposeFields) => api.post<PurposeSettings>(`${ROOT}/purposes`, body),
  change: (key: string, body: PurposeFields) =>
    api.put<PurposeSettings>(`${ROOT}/purposes/${encodeURIComponent(key)}`, body),
  reset: (key: string) =>
    api.delete<PurposeSettings>(`${ROOT}/purposes/${encodeURIComponent(key)}`),
  order: (keys: string[]) => api.put<PurposeSettings>(`${ROOT}/order`, { keys }),
  classify: (key: string, solver: string, levels: Record<string, Level>) =>
    api.put<PurposeSettings>(`${ROOT}/formats/${encodeURIComponent(key)}`, { solver, levels }),
  resetFormat: (key: string) =>
    api.delete<PurposeSettings>(`${ROOT}/formats/${encodeURIComponent(key)}`),
}

export const isUsed = (one: FormatSetting) => Object.keys(one.levels).length > 0

/**
 * 표에 세우는 차례 — 등록했는데 분류하지 않은 것이 맨 앞이다. 그 카드는 일반 화면에 안 나온다.
 * 분류하지 않은 기본 형식(광학 · 전기 …)은 따로 준다: 늘 있는 것이라 할 일처럼 보이면 안 된다.
 */
export function arrange(formats: FormatSetting[]) {
  const waiting = formats.filter((one) => !isUsed(one) && !one.builtin)
  const used = formats
    .filter(isUsed)
    .sort((a, b) => a.solver.localeCompare(b.solver, 'ko') || a.label.localeCompare(b.label, 'ko'))
  return { waiting, used, unused: formats.filter((one) => !isUsed(one) && one.builtin) }
}
