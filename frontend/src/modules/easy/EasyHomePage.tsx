/** 일반 모드의 홈 — **무엇을 하러 왔나** 세 갈래와, 하던 것(ADR 0097). */

import { useState } from 'react'
import { Search } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'

import { commissionsApi } from '@/modules/commissions/api'
import { basketHref } from '@/modules/easy/EasyBasketsPage'
import { RequestStatus } from '@/modules/easy/RequestTable'
import { MATERIAL_LIMIT, easyApi, pickFormat, stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, SolverState } from '@/modules/easy/api'
import { flowHref } from '@/modules/easy/flow'
import { useBaskets, useRecent } from '@/modules/easy/store'
import type { RecentPull } from '@/modules/easy/store'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Stamp } from '@/shared/components/Stamp'
import { Badge } from '@/shared/components/ui/badge'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import { Input } from '@/shared/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/shared/components/ui/table'
import { useResource } from '@/shared/hooks/useResource'

const SHOWN = 5

/** 받은 뒤로 권하는 카드가 바뀌었나. 재료를 못 찾으면(지워짐) 말하지 않는다. */
export function isStale(one: RecentPull, now: Map<string, MaterialPurposes>): boolean {
  return one.materials.some((id) => {
    const row = now.get(id)
    if (!row) return false
    const best = pickFormat(stateFor(row, one.purpose, one.solver) as SolverState | undefined)
    const had = one.cards.find((card) => card.material_id === id)
    if (!best) return false
    // 시험을 골라 만든 카드는 권하는 카드와 다른 것이 정상이다.
    if (had && one.chosen?.includes(had.card_id)) return false
    // 사람이 일부러 다른 형식을 받았을 수 있다 — 같은 형식의 카드가 바뀐 것만 본다.
    const same = (stateFor(row, one.purpose, one.solver) as SolverState).formats.find(
      (format) => format.key === had?.format
    )
    return had ? Boolean(same?.card_id && same.card_id !== had.card_id) : true
  })
}

const STARTS = [
  {
    title: '재료 하나로 카드 받기',
    hint: '재료, 사용목적, 시험데이터, 솔버를 차례로 고릅니다',
    to: '/easy/cards',
    action: '시작',
  },
  {
    title: '제품군 · 여러 재료 한 번에',
    hint: '제품이나 트리에서 여러 개를 체크해 한 파일로 받습니다',
    to: '/easy/cards?multi=1',
    action: '시작',
  },
  {
    title: '필요한 카드가 없어요',
    hint: '재료와 사용목적만 고르면 요청서가 채워집니다',
    to: '/easy/requests/new',
    action: '요청하기',
  },
]

export default function EasyHomePage() {
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const { recent } = useRecent()
  const { baskets } = useBaskets()
  const requests = useResource(() => commissionsApi.list({ scope: 'mine', limit: SHOWN }), [])
  const pulls = recent.slice(0, SHOWN)
  const ids = [...new Set(pulls.flatMap((one) => one.materials))].slice(0, MATERIAL_LIMIT)
  const states = useResource(() => easyApi.readiness(ids), [ids.join()])
  const now = new Map((states.data ?? []).map((one) => [one.material_id, one]))

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">무엇을 찾으세요?</h1>
        <p className="text-muted-foreground mt-1 text-sm">재료명, 제품, 부품명, 부품코드 무엇이든</p>
      </div>
      <form
        className="relative"
        onSubmit={(event) => {
          event.preventDefault()
          navigate(flowHref({ q: q.trim() }))
        }}
      >
        <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-5 -translate-y-1/2" />
        <Input
          type="search"
          aria-label="재료 · 제품 · 부품 찾기"
          placeholder="예: 후면커버, PC/ABS"
          className="h-12 pr-20 pl-10 text-base"
          value={q}
          onChange={(event) => setQ(event.target.value)}
        />
        <Button type="submit" className="absolute top-1/2 right-2 -translate-y-1/2">
          찾기
        </Button>
      </form>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {STARTS.map((one, index) => (
          <Card key={one.title}>
            <CardHeader>
              <CardTitle>{one.title}</CardTitle>
              <p className="text-muted-foreground">{one.hint}</p>
            </CardHeader>
            <CardContent className="mt-auto">
              <Button variant={index === 0 ? 'default' : 'outline'} asChild>
                <Link to={one.to}>{one.action}</Link>
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid items-start grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <Card>
          <CardHeader>
            <CardTitle>최근 받은 카드</CardTitle>
          </CardHeader>
          <CardContent>
            {pulls.length === 0 ? (
              <p className="text-muted-foreground">아직 받은 카드가 없습니다.</p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>재료</TableHead>
                    <TableHead>목적 · 솔버</TableHead>
                    <TableHead>받은 날</TableHead>
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {pulls.map((one) => (
                    <TableRow key={`${one.at}${one.label}`}>
                      <TableCell>
                        <Link
                          className="font-medium hover:underline"
                          to={flowHref({
                            materials: one.materials,
                            multi: one.materials.length > 1,
                            purpose: one.purpose,
                            cards: one.chosen,
                            solver: one.solver,
                            step: 'card',
                          })}
                        >
                          {one.label}
                        </Link>
                      </TableCell>
                      <TableCell>{one.shown}</TableCell>
                      <TableCell>
                        <Stamp at={one.at} />
                      </TableCell>
                      <TableCell>
                        {states.data &&
                          (isStale(one, now) ? (
                            <Badge
                              variant="outline"
                              className="border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200"
                            >
                              새 카드 있음 — 다시 받기
                            </Badge>
                          ) : (
                            <Badge variant="outline">최신</Badge>
                          ))}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>
                <Link to="/easy/requests" className="hover:underline">
                  내 요청
                </Link>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              <ErrorNotice error={requests.error} />
              {requests.data?.items.length === 0 && (
                <p className="text-muted-foreground">낸 요청이 없습니다.</p>
              )}
              {requests.data?.items.map((one) => (
                <div key={one.id} className="flex items-center justify-between gap-2">
                  <Link to={`/commissions/${one.id}`} className="min-w-0 truncate hover:underline">
                    {one.title}
                  </Link>
                  <RequestStatus item={one} />
                </div>
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>
                <Link to="/easy/baskets" className="hover:underline">
                  내 바구니
                </Link>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {baskets.length === 0 && (
                <p className="text-muted-foreground">저장한 재료 묶음이 없습니다.</p>
              )}
              {baskets.slice(0, SHOWN).map((one) => (
                <Link
                  key={one.id}
                  to={basketHref(one, 'purpose')}
                  className="block truncate hover:underline"
                >
                  {one.name} · 재료 {one.materials.length}종
                </Link>
              ))}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  )
}
