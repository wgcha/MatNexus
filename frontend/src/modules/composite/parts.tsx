/** 역공학 실행 · 추정 물성 두 화면이 함께 쓰는 조각. */

import type { InverseFixed } from '@/modules/composite/api'
import { PAGE, fixedText } from '@/modules/composite/format'
import { Badge } from '@/shared/components/ui/badge'
import { Button } from '@/shared/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { formatScalar } from '@/shared/units'

/** 실제 시험과 견준 적이 없는 절차라는 표시. **값을 보이는 화면마다 단다.** */
export function UnverifiedBadge({ reason }: { reason?: string | null }) {
  if (!reason) return null
  return (
    <Badge
      variant="outline"
      className="border-amber-500/60 text-amber-800 dark:text-amber-300"
      title={reason}
    >
      검증 전
    </Badge>
  )
}

/** 맞추지 않고 정해 둔 것. 추정값은 이 가정 아래에서만 맞다. */
export function FixedTable({ rows }: { rows: InverseFixed[] }) {
  return (
    <Table aria-label="고정한 값" className="text-sm">
      <TableHeader>
        <TableRow>
          <TableHead>항목</TableHead>
          <TableHead>값</TableHead>
          <TableHead>출처</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((one) => (
          <TableRow key={one.label}>
            <TableCell>{one.label}</TableCell>
            <TableCell>{fixedText(one)}</TableCell>
            <TableCell>{one.source}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** 구성 — 층마다 한 줄. 지금 절차는 한 층(시편 전체)이다. */
export function LayerTable({
  layers,
}: {
  layers: { position: number; material_name: string; thickness?: number | null; estimated: boolean }[]
}) {
  return (
    <Table aria-label="구성" className="text-sm">
      <TableHeader>
        <TableRow>
          <TableHead>층</TableHead>
          <TableHead>재료</TableHead>
          <TableHead>두께</TableHead>
          <TableHead>물성</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {layers.map((one) => (
          <TableRow key={one.position}>
            <TableCell>{one.position}</TableCell>
            <TableCell>{one.material_name}</TableCell>
            <TableCell>{one.thickness == null ? '시편 두께' : formatScalar(one.thickness, 'm')}</TableCell>
            <TableCell>{one.estimated ? '추정' : '고정'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export function Pager({
  total,
  offset,
  onMove,
}: {
  total: number
  offset: number
  onMove: (offset: number) => void
}) {
  if (total <= PAGE) return null
  return (
    <div className="flex items-center justify-end gap-2 text-sm">
      <span>
        {offset + 1}~{Math.min(offset + PAGE, total)} / {total}건
      </span>
      <Button
        size="sm"
        variant="outline"
        disabled={offset === 0}
        onClick={() => onMove(Math.max(0, offset - PAGE))}
      >
        이전
      </Button>
      <Button
        size="sm"
        variant="outline"
        disabled={offset + PAGE >= total}
        onClick={() => onMove(offset + PAGE)}
      >
        다음
      </Button>
    </div>
  )
}
