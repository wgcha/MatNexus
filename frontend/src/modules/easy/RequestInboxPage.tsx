/** 요청 접수함(관리 모드) — 받은 의뢰를 상태로 모아 본다. 처리는 의뢰 상세에서. */

import { useState } from 'react'
import { Link } from 'react-router-dom'

import { commissionsApi } from '@/modules/commissions/api'
import { RequestTable } from '@/modules/easy/RequestTable'
import { useAuth } from '@/shared/auth/AuthContext'
import { isSystemAdmin } from '@/shared/auth/roles'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import { useResource } from '@/shared/hooks/useResource'
import { cn } from '@/shared/lib/utils'

const LIMIT = 200

/** 아직 손이 가는 상태. 끝난 것(완료 · 반려)은 기본으로 접는다. */
const OPEN = ['submitted', 'accepted', 'in_progress', 'on_hold', 'delivered']

export default function RequestInboxPage() {
  const [status, setStatus] = useState<string | null>(null)
  // 시스템 관리자는 전사를 본다 — 받는 부서에 속하지 않아도 밀린 요청이 보여야 한다.
  const everywhere = isSystemAdmin(useAuth().user)
  const scope = everywhere ? 'all' : 'received'
  const page = useResource(() => commissionsApi.list({ scope, limit: LIMIT }), [scope])
  const statuses = useResource(() => commissionsApi.statuses(), [])
  const items = page.data?.items ?? []
  const shown = items.filter((one) => (status ? one.status === status : OPEN.includes(one.status)))
  const tiles = (statuses.data ?? []).filter((one) => OPEN.includes(one.key))

  return (
    <div>
      <PageHeader
        title="요청 접수함"
        description={`${everywhere ? '모든 부서의' : '우리 부서가 받은'} 요청입니다. 줄을 열어 접수 · 시험 연결 · 결과 전달을 합니다.`}
        actions={
          <Button variant="outline" asChild>
            <Link to="/commissions">측정 의뢰 전체</Link>
          </Button>
        }
      />
      <ErrorNotice error={page.error ?? statuses.error} className="mb-4" />
      {page.data && (
        <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {tiles.map((one) => (
            <button
              key={one.key}
              type="button"
              aria-pressed={status === one.key}
              onClick={() => setStatus(status === one.key ? null : one.key)}
              className={cn(
                'hover:bg-muted rounded-lg border p-3 text-left',
                status === one.key && 'border-foreground'
              )}
            >
              <span className="block text-sm">{one.label}</span>
              <span className="text-2xl font-semibold tabular-nums">
                {items.filter((item) => item.status === one.key).length}
              </span>
            </button>
          ))}
        </div>
      )}
      {page.data &&
        (shown.length > 0 ? (
          <RequestTable items={shown} side="received" />
        ) : (
          <EmptyState title="처리할 요청이 없습니다" hint="끝난 요청은 「측정 의뢰 전체」 에서 봅니다." />
        ))}
      {page.data && page.data.total > items.length && (
        <p className="text-muted-foreground mt-3 text-sm">
          요청 {page.data.total}건 중 최근 {LIMIT}건으로 셌습니다.
        </p>
      )}
    </div>
  )
}
