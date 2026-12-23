/** 카드의 소성 곡선 — 속도별 표가 있으면 속도마다 한 줄. 표가 없는 카드면 아무것도 안 그린다. */

import type { BlockSpec, PropertyCard } from '@/modules/fitting/api'
import { CurveChart } from '@/modules/tests/CurveChart'
import { axisLabel, formatScalar, toDisplay } from '@/shared/units'

/** 두 번째 속도부터의 선 — `CurveChart` 의 `tone` 은 Tailwind 클래스다. */
const TONES = [
  'stroke-sky-600 dark:stroke-sky-400',
  'stroke-emerald-600 dark:stroke-emerald-400',
  'stroke-amber-600 dark:stroke-amber-400',
  'stroke-rose-600 dark:stroke-rose-400',
  'stroke-violet-600 dark:stroke-violet-400',
]

export function CardCurve({ specs, card }: { specs: BlockSpec[]; card: PropertyCard }) {
  const blocks = card.blocks as Record<string, { rows?: Record<string, unknown>[] } | undefined>
  const key = blocks.rate_table?.rows?.length ? 'rate_table' : 'table'
  const spec = specs.find((one) => one.key === key)
  const x = spec?.rows.find((one) => one.key === 'plastic_strain')
  const y = spec?.rows.find((one) => one.key === 'true_stress')
  const rate = spec?.rows.find((one) => one.key === 'strain_rate')
  if (!x || !y) return null

  const curves = new Map<number, [number, number][]>()
  for (const row of blocks[key]?.rows ?? []) {
    const at = Number(row.strain_rate ?? 0)
    const point: [number, number] = [
      toDisplay(Number(row.plastic_strain), x.si_unit),
      toDisplay(Number(row.true_stress), y.si_unit),
    ]
    if (point.every(Number.isFinite)) curves.set(at, [...(curves.get(at) ?? []), point])
  }
  const lines = [...curves].sort((a, b) => a[0] - b[0])
  if (lines.length === 0) return null
  const name = (at: number) => (rate ? formatScalar(at, rate.si_unit) : '소성 표')
  return (
    <CurveChart
      points={lines[0][1]}
      pointsLabel={name(lines[0][0])}
      xLabel={axisLabel(x.label, x.si_unit)}
      yLabel={axisLabel(y.label, y.si_unit)}
      height={320}
      background={lines.slice(1).map(([at, points], index) => ({
        points,
        label: name(at),
        tone: TONES[index % TONES.length],
      }))}
    />
  )
}
