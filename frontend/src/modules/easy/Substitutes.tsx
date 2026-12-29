/**
 * 대체 재료 — 쓸 카드가 없을 때, 물성이 가깝고 **그 카드가 있는** 재료.
 *
 * 점수로 말하지 않고 값을 나란히 세운다 — 써도 되는지는 해석하는 사람이 정한다. 고르는 규칙은
 * 서버(`fitting/substitutes.py`)에 있다.
 */

import { easyApi } from '@/modules/easy/api'
import type { Purpose, Substitutes } from '@/modules/easy/api'
import { STATUS_LABELS } from '@/modules/fitting/api'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Badge } from '@/shared/components/ui/badge'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/shared/components/ui/dialog'
import { Skeleton } from '@/shared/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'
import { formatScalar } from '@/shared/units'

const SOURCES: Record<string, string> = {
  measured: '시험',
  declared: '적어 둔 값',
  card: '카드',
  literature: '문헌',
}

const TITLE = '대신 쓸 수 있는 재료'

interface Props {
  materialId: string
  materialName: string
  purpose: Purpose
  solver: string
  /** 단추의 말 — 하나를 볼 때는 카드로 가고, 여러 재료에서는 그 줄을 바꾼다. */
  action: string
  onPick: (materialId: string) => void
  /** 이미 고른 재료 — 두 번 담지 못한다. */
  taken?: string[]
}

const percent = (difference: number) => {
  const rounded = Math.round(difference * 100)
  return rounded === 0 ? '같음' : `${rounded > 0 ? '+' : '−'}${Math.abs(rounded)}%`
}

/** 비어 있는 까닭 — 「없다」 와 「견줄 수 없다」 는 다음에 할 일이 다르다. */
function emptyReason(found: Substitutes, purpose: Purpose): string {
  if (found.checked === 0) return `같은 재료군에 ${purpose.label} 카드가 있는 다른 재료가 없습니다.`
  if (found.lacking.length > 0)
    return `이 재료에 견줄 값(${found.lacking.join(' 또는 ')})이 없어 찾지 못했습니다. 시험 결과를 채택하거나 시료 · 재료에 값을 적으면 찾을 수 있습니다.`
  if (found.unknown === found.checked)
    return `카드가 있는 재료 ${found.checked}종에 견줄 값이 없어 찾지 못했습니다.`
  return (
    `카드가 있는 재료 ${found.checked}종 가운데 물성이 가까운 것이 없습니다.` +
    (found.unknown > 0 ? ` ${found.unknown}종은 견줄 값이 없습니다.` : '')
  )
}

function SubstituteTable({ materialId, materialName, purpose, solver, action, onPick, taken }: Props) {
  const found = useResource(
    () => easyApi.substitutes(materialId, purpose.key, solver),
    [materialId, purpose.key, solver]
  )
  const data = found.data
  if (!data)
    return found.error ? <ErrorNotice error={found.error} /> : <Skeleton className="h-32 w-full" />
  if (data.items.length === 0) return <p>{emptyReason(data, purpose)}</p>

  // 재료마다 견준 물성이 다를 수 있다 — 하나라도 견준 물성은 열로 세운다.
  const columns = [
    ...new Map(data.items.flatMap((one) => one.values).map((one) => [one.key, one])).values(),
  ]
  return (
    <div className="space-y-3">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>재료</TableHead>
            {columns.map((one) => (
              <TableHead key={one.key}>{one.label}</TableHead>
            ))}
            <TableHead>카드</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow className="bg-muted/50">
            <TableCell className="font-medium">{materialName} (찾는 재료)</TableCell>
            {columns.map((one) => (
              <TableCell key={one.key}>{formatScalar(one.mine, one.si_unit)}</TableCell>
            ))}
            <TableCell>맞는 카드 없음</TableCell>
            <TableCell />
          </TableRow>
          {data.items.map((item) => (
            <TableRow key={item.material_id}>
              <TableCell>
                <span className="font-medium">{item.material_name}</span>{' '}
                {item.same_grade ? (
                  <Badge variant="outline">같은 Grade</Badge>
                ) : (
                  !item.same_category && <Badge variant="outline">{item.category}</Badge>
                )}
              </TableCell>
              {columns.map((column) => {
                const value = item.values.find((one) => one.key === column.key)
                if (!value) return <TableCell key={column.key}>값 없음</TableCell>
                return (
                  <TableCell key={column.key} title={`출처: ${SOURCES[value.theirs_source]}`}>
                    {formatScalar(value.theirs, value.si_unit)}{' '}
                    <span
                      className={
                        value.close
                          ? 'text-emerald-700 dark:text-emerald-400'
                          : 'text-amber-700 dark:text-amber-400'
                      }
                    >
                      {percent(value.difference)}
                    </span>
                  </TableCell>
                )
              })}
              <TableCell>
                {item.format_label} · {STATUS_LABELS[item.card_status] ?? item.card_status}
              </TableCell>
              <TableCell className="text-right">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={taken?.includes(item.material_id)}
                  aria-label={`${item.material_name} ${action}`}
                  onClick={() => onPick(item.material_id)}
                >
                  {taken?.includes(item.material_id) ? '이미 고름' : action}
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {data.items.some((one) => one.basis === 'grade') && (
        <p>
          {data.lacking.length > 0
            ? `이 재료에 ${data.lacking.join(' · ')} 값이 없어 Grade 가 같은 재료만 보였습니다.`
            : 'Grade 만 같고 강도 같은 핵심 물성은 견주지 못한 재료가 섞여 있습니다.'}
        </p>
      )}
      <p className="text-muted-foreground text-sm">
        {columns.length > 0 &&
          `찾는 재료의 값: ${columns.map((one) => `${one.label} ${SOURCES[one.mine_source]}`).join(', ')}. `}
        {data.found > data.items.length && `가까운 ${data.found}종 중 ${data.items.length}종. `}
        다른 재료의 카드이므로 두께 · 온도 · 용도가 맞는지 확인한 뒤 쓰세요.
      </p>
    </div>
  )
}

export function SubstituteCard(props: Props) {
  return (
    <Card className="mt-4">
      <CardHeader>
        <CardTitle>{TITLE}</CardTitle>
        <p className="text-muted-foreground">
          {props.purpose.label} 카드가 있고 물성이 가까운 순서
        </p>
      </CardHeader>
      <CardContent>
        <SubstituteTable {...props} />
      </CardContent>
    </Card>
  )
}

export function SubstituteDialog({ onClose, ...props }: Props & { onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>
            {props.materialName} — {TITLE}
          </DialogTitle>
          <DialogDescription>고르면 이 파일에서 그 재료의 카드로 바꿉니다.</DialogDescription>
        </DialogHeader>
        <SubstituteTable {...props} />
      </DialogContent>
    </Dialog>
  )
}
