/**
 * 역공학 실행 — **지금 무엇이 돌고 있고, 무엇이 끝났나**(ADR 0110).
 *
 * 시작은 여기서 하지 않는다. 표준 시편은 그 시험의 「처리」 탭에 있는 「역공학 처리」 로 돌린다 —
 * 치수와 조건이 거기 있다.
 */

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { InverseStatus } from '@/modules/composite/InverseStatus'
import { POLL_MS, compositeApi, isActive, jobsText, lawNames } from '@/modules/composite/api'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'

const PAGE = 50

const when = (raw: string): string =>
  new Date(raw).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' })

export default function InverseRunsPage() {
  const [offset, setOffset] = useState(0)
  const { data, error, reload } = useResource(
    () => compositeApi.runs({ limit: PAGE, offset }),
    [offset]
  )
  const moving = data?.items.some(isActive) ?? false
  useEffect(() => {
    if (!moving) return
    const timer = setInterval(reload, POLL_MS)
    return () => clearInterval(timer)
  }, [moving, reload])

  return (
    <div className="space-y-6">
      <PageHeader
        title="역공학 실행"
        description="굽힘시험의 「처리」 탭에서 「역공학 처리」 로 시작한 해석의 진행 상태와 결과입니다."
      />
      <ErrorNotice error={error} />
      {data?.total === 0 && (
        <EmptyState
          title="아직 실행한 것이 없습니다."
          hint="굽힘시험을 열어 「처리」 탭에서 「역공학 처리」 를 누르면 여기에 나타납니다."
        />
      )}
      {data && data.total > 0 && (
        <Table aria-label="역공학 실행" className="text-sm">
          <TableHeader>
            <TableRow>
              <TableHead>시작</TableHead>
              <TableHead>재료</TableHead>
              <TableHead>시험</TableHead>
              <TableHead>경화식</TableHead>
              <TableHead>상태</TableHead>
              <TableHead>해석</TableHead>
              <TableHead>실행한 사람</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.items.map((one) => (
              <TableRow key={one.id}>
                <TableCell>
                  <Link to={`/composite/inverse/${one.id}`} className="underline">
                    {when(one.created_at)}
                  </Link>
                </TableCell>
                <TableCell>{one.material_name}</TableCell>
                <TableCell>{one.test_name}</TableCell>
                <TableCell>{lawNames(one.laws)}</TableCell>
                <TableCell>
                  <InverseStatus run={one} />
                </TableCell>
                <TableCell>{jobsText(one)}</TableCell>
                <TableCell>{one.created_by ?? '없음'}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {data && data.total > PAGE && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <span>
            {offset + 1}~{Math.min(offset + PAGE, data.total)} / {data.total}건
          </span>
          <Button
            size="sm"
            variant="outline"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE))}
          >
            이전
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            다음
          </Button>
        </div>
      )}
    </div>
  )
}
