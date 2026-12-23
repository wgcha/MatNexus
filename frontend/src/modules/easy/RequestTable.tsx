/** 의뢰 줄 — 「내 요청」 과 「요청 접수함」 이 함께 쓴다. 상세는 기존 측정 의뢰 화면이다. */

import { Link } from 'react-router-dom'

import { STATUS_TONES } from '@/modules/commissions/api'
import type { Commission } from '@/modules/commissions/api'
import { Stamp } from '@/shared/components/Stamp'
import { Badge } from '@/shared/components/ui/badge'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'

export function RequestStatus({ item }: { item: Commission }) {
  return (
    <Badge variant="outline" className={STATUS_TONES[item.status] ?? ''}>
      {item.status_label}
    </Badge>
  )
}

export function RequestTable({
  items,
  side,
}: {
  items: Commission[]
  /** 어느 쪽에서 보나 — 상대 부서만 적는다. */
  side: 'mine' | 'received'
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="w-px">번호</TableHead>
          <TableHead>요청</TableHead>
          <TableHead>{side === 'mine' ? '받는 부서' : '낸 사람 → 받는 부서'}</TableHead>
          <TableHead>상태</TableHead>
          <TableHead>진행</TableHead>
          <TableHead>희망일</TableHead>
          <TableHead>낸 날</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((one) => (
          <TableRow key={one.id}>
            <TableCell>{one.seq}</TableCell>
            <TableCell>
              <Link to={`/commissions/${one.id}`} className="font-medium hover:underline">
                {one.title}
              </Link>
            </TableCell>
            <TableCell>
              {side === 'mine'
                ? one.lab_workspace.name
                : `${[one.created_by, one.requester_workspace.name].filter(Boolean).join(' · ')} → ${one.lab_workspace.name}`}
            </TableCell>
            <TableCell>
              <RequestStatus item={one} />
            </TableCell>
            <TableCell>
              {one.progress.done}/{one.progress.total}
            </TableCell>
            <TableCell>{one.due_on ?? '—'}</TableCell>
            <TableCell>
              <Stamp at={one.created_at} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
