/** 내 바구니 — 이름 붙여 둔 재료 묶음. 이 브라우저에만 있다(`store.ts`). */

import { useState } from 'react'
import { Link } from 'react-router-dom'

import { flowHref } from '@/modules/easy/flow'
import { useBaskets } from '@/modules/easy/store'
import type { Basket } from '@/modules/easy/store'
import { ConfirmDialog } from '@/shared/components/ConfirmDialog'
import { EmptyState } from '@/shared/components/EmptyState'
import { PageHeader } from '@/shared/components/PageHeader'
import { Stamp } from '@/shared/components/Stamp'
import { Button } from '@/shared/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'

export function basketHref(one: Basket, step: 'material' | 'purpose'): string {
  return flowHref({ materials: one.materials, multi: true, step })
}

export default function EasyBasketsPage() {
  const { baskets, remove } = useBaskets()
  const [leaving, setLeaving] = useState<Basket | null>(null)
  return (
    <div>
      <PageHeader
        title="내 바구니"
        description="자주 쓰는 재료 묶음입니다. 이 브라우저에 저장되어 다른 PC 에서는 보이지 않습니다."
        actions={
          <Button asChild>
            <Link to="/easy/cards?multi=1">새로 담기</Link>
          </Button>
        }
      />
      {baskets.length === 0 ? (
        <EmptyState
          title="저장한 바구니가 없습니다"
          hint="재료를 여러 개 고른 뒤 「바구니 저장」 을 누르면 여기에 남습니다."
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>이름</TableHead>
              <TableHead>재료</TableHead>
              <TableHead>바꾼 날</TableHead>
              <TableHead className="w-px" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {baskets.map((one) => (
              <TableRow key={one.id}>
                <TableCell className="font-medium">{one.name}</TableCell>
                <TableCell>{one.materials.length}종</TableCell>
                <TableCell>
                  <Stamp at={one.at} />
                </TableCell>
                <TableCell>
                  <div className="flex gap-2">
                    <Button size="sm" asChild>
                      <Link to={basketHref(one, 'purpose')}>카드 받기</Link>
                    </Button>
                    <Button size="sm" variant="outline" asChild>
                      <Link to={basketHref(one, 'material')}>재료 고치기</Link>
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setLeaving(one)}>
                      지우기
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {leaving && (
        <ConfirmDialog
          open
          title="바구니 지우기"
          body={`「${leaving.name}」(재료 ${leaving.materials.length}종) 묶음을 지웁니다. 재료와 카드는 그대로입니다.`}
          confirmLabel="지우기"
          onClose={() => setLeaving(null)}
          onConfirm={() => {
            remove(leaving.id)
            setLeaving(null)
          }}
        />
      )}
    </div>
  )
}
