/** 내 요청 — 내가 낸 측정 의뢰. 고급의 「측정 의뢰 › 내가 낸 것」 과 같은 줄이다. */

import { Link } from 'react-router-dom'

import { commissionsApi } from '@/modules/commissions/api'
import { RequestTable } from '@/modules/easy/RequestTable'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import { Button } from '@/shared/components/ui/button'
import { useResource } from '@/shared/hooks/useResource'

const LIMIT = 200

export default function EasyRequestsPage() {
  const page = useResource(() => commissionsApi.list({ scope: 'mine', limit: LIMIT }), [])
  return (
    <div>
      <PageHeader
        title="내 요청"
        description="요청을 누르면 진행 이력과 받는 부서의 답을 봅니다."
        actions={
          <Button asChild>
            <Link to="/easy/requests/new">새 요청</Link>
          </Button>
        }
      />
      <ErrorNotice error={page.error} className="mb-4" />
      {page.data?.items.length === 0 && (
        <EmptyState
          title="낸 요청이 없습니다"
          hint="필요한 카드가 없을 때 요청하면 여기에서 진행 상황을 봅니다."
        />
      )}
      {page.data && page.data.items.length > 0 && (
        <RequestTable items={page.data.items} side="mine" />
      )}
      {page.data && page.data.total > page.data.items.length && (
        <p className="text-muted-foreground mt-3 text-sm">최근 {LIMIT}건만 표시했습니다.</p>
      )}
    </div>
  )
}
