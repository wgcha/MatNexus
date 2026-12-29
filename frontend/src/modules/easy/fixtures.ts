/** 시험용 — 목적 표 한 줄과 재료 한 종의 준비 상태. */

import type { FormatState, MaterialPurposes, Purpose, State } from '@/modules/easy/api'

export const DROP: Purpose = {
  key: 'drop',
  label: '낙하 · 충격',
  hint: '낙하, 충돌',
  models: '변형률속도 의존 소성',
  basic_note: '속도 의존 없음',
  unsupported: [],
  solvers: [{ key: 'dyna', label: 'LS-DYNA' }],
}

export function format(key: string, level: 'full' | 'basic', card: string | null): FormatState {
  return {
    key,
    label: key,
    extension: 'k',
    level,
    ready: card !== null,
    card_id: card,
    card_code: card && `C-${card}`,
    card_status: card && 'published',
    missing: card ? [] : [{ label: '속도별 소성 표', tests: ['고속 인장'], has_data: false }],
  }
}

export function material(id: string, state: State, formats: FormatState[], catalog?: string): MaterialPurposes {
  const full = formats.filter((one) => one.level === 'full')
  const wanted = full.some((one) => one.ready) ? null : (full[0]?.key ?? null)
  return {
    material_id: id,
    material_code: `M-${id}`,
    material_name: `재료 ${id}`,
    catalog_material_id: catalog ?? null,
    catalog_material_name: catalog ? '문헌 재료' : null,
    chosen: null,
    purposes: [{ key: 'drop', state, solvers: [{ key: 'dyna', label: 'LS-DYNA', state, formats, wanted }] }],
  }
}
