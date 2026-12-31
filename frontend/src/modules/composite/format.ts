/** 역공학 두 화면이 값을 적는 법. */

import type { InverseFixed, InverseRow } from '@/modules/composite/api'
import { formatScalar } from '@/shared/units'

export const PAGE = 20

/** 비율은 % 로 읽는다 — 하중 오차 0.0123 은 1.23 %. */
export function percent(value: number | undefined): string {
  return value == null ? '없음' : `${(value * 100).toPrecision(3)} %`
}

export function shown(value: number | undefined, unit: string): string {
  return value == null ? '없음' : formatScalar(value, unit)
}

export function when(raw: string): string {
  return new Date(raw).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' })
}

export function fixedText(one: InverseFixed): string {
  return one.text ?? (one.value == null ? '없음' : formatScalar(one.value, one.si_unit))
}

/** 실행이 다룬 재료 이름 — 층이 여럿이면 모두 적는다. */
export function layerNames(row: InverseRow): string {
  return row.layers.map((one) => one.material_name).join(' / ')
}
