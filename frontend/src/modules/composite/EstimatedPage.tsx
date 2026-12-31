/**
 * 추정 물성 목록 — 역공학 실행이 낸 값을 **층마다 한 줄**로(ADR 0026 D3).
 *
 * 잰 값과 섞지 않는다. 재료 화면과 물성 검색에는 안 서고, 여기서 카드로 만든 것만 카드 목록에 선다.
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'

import { compositeApi } from '@/modules/composite/api'
import { PAGE, fixedText, percent, shown } from '@/modules/composite/format'
import { Pager, UnverifiedBadge } from '@/modules/composite/parts'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { PageHeader } from '@/shared/components/PageHeader'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'

export default function EstimatedPage() {
  const [offset, setOffset] = useState(0)
  const { data, error } = useResource(() => compositeApi.runs({ limit: PAGE, offset }), [offset])

  return (
    <div className="space-y-4">
      <PageHeader
        title="추정 물성"
        description="역공학으로 찾은 값입니다. 고정한 값과 유효 범위 안에서만 맞습니다."
      />
      <ErrorNotice error={error} />
      {data?.total === 0 && (
        <EmptyState
          title="아직 추정한 물성이 없습니다."
          action={
            <Link to="/composite/inverse" className="text-sm underline">
              역공학 실행으로 가기
            </Link>
          }
        />
      )}
      {data && data.total > 0 && (
        <Table aria-label="추정 물성" className="text-sm">
          <TableHeader>
            <TableRow>
              <TableHead>재료</TableHead>
              <TableHead>층</TableHead>
              <TableHead>탄성계수 E</TableHead>
              <TableHead>항복응력 (소성변형률 0.2%)</TableHead>
              <TableHead>유효 소성변형률</TableHead>
              <TableHead>하중 오차</TableHead>
              <TableHead>고정한 값</TableHead>
              <TableHead>상태</TableHead>
              <TableHead>카드</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.items.flatMap((row) =>
              row.layers
                .filter((layer) => layer.estimated)
                .map((layer) => (
                  <TableRow key={`${row.id}-${layer.position}`}>
                    <TableCell>
                      <Link to={`/composite/estimated/${row.id}`} className="underline">
                        {layer.material_name}
                      </Link>
                    </TableCell>
                    <TableCell>
                      {layer.position} / {row.layers.length}
                    </TableCell>
                    <TableCell>{shown(row.values.youngs_modulus_fit, 'Pa')}</TableCell>
                    <TableCell>{shown(row.values.yield_stress_fit, 'Pa')}</TableCell>
                    <TableCell>0 ~ {shown(row.values.plastic_strain_max, '1')}</TableCell>
                    <TableCell>{percent(row.values.force_rmse)}</TableCell>
                    <TableCell className="max-w-72 whitespace-normal">
                      {row.fixed.map((one) => `${one.label} ${fixedText(one)}`).join(' · ')}
                    </TableCell>
                    <TableCell>
                      <UnverifiedBadge reason={row.verification} />
                    </TableCell>
                    <TableCell>{row.cards.length > 0 ? `${row.cards.length}장` : '없음'}</TableCell>
                  </TableRow>
                ))
            )}
          </TableBody>
        </Table>
      )}
      <Pager total={data?.total ?? 0} offset={offset} onMove={setOffset} />
    </div>
  )
}
