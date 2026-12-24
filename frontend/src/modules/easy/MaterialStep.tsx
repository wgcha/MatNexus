/**
 * 1단계 — 재료 찾기. **검색과 트리가 같은 자리에 담는다.**
 *
 * 재료명을 아는 사람은 검색으로, 제품이나 부품만 아는 사람은 트리로 온다. 「여러 개」 에서는
 * 어디서 체크하든 담은 재료 한 목록에 쌓인다.
 */

import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight, Search, X } from 'lucide-react'

import { MATERIAL_LIMIT, easyApi, stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, PartTree, Purpose, State } from '@/modules/easy/api'
import type { Flow } from '@/modules/easy/flow'
import { BasketDialog, Segmented, StateLegend, StateMark } from '@/modules/easy/parts'
import { materialsApi } from '@/modules/materials/api'
import type { Classification } from '@/modules/materials/api'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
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
import { cn } from '@/shared/lib/utils'

interface Named {
  id: string
  name: string
}

interface Hit extends Named {
  code: string
  group: string
  /** 이름이 아니라 제품 · 부품으로 걸렸으면 그 까닭. */
  why?: string
}

interface PickProps {
  picked: Set<string>
  multi: boolean
  /** 하나만: 고르면 다음으로. 여러 개: 넣거나 뺀다. */
  onPick: (ids: string[], on: boolean) => void
}

const HITS = 30

/** 이름 · 분류로 찾은 것과 제품 · 부품으로 찾은 것을 한 목록으로. */
async function findMaterials(q: string): Promise<{ hits: Hit[]; more: boolean }> {
  const byName = materialsApi.list({ q: q || undefined, limit: HITS })
  if (!q) {
    const page = await byName
    return { hits: page.items.map(toHit), more: page.total > page.items.length }
  }
  const [named, used, tree] = await Promise.all([
    byName,
    materialsApi.list({ use: q, limit: HITS }),
    easyApi.partTree(),
  ])
  const found = new Map<string, Hit>()
  for (const one of named.items) found.set(one.id, toHit(one))
  const wanted = q.toLowerCase()
  const where = new Map<string, string>()
  const byCode: string[] = []
  for (const product of tree.products)
    for (const part of product.parts) {
      const code = part.part_codes.find((one) => one.toLowerCase().includes(wanted))
      if (!code && ![product.product, part.part].some((one) => one.toLowerCase().includes(wanted)))
        continue
      const said = [product.product, part.part, code].filter(Boolean).join(' · ')
      for (const one of part.materials) {
        if (!where.has(one.id)) where.set(one.id, said)
        if (code) byCode.push(one.id)
      }
    }
  // `q` 도 용도를 본다 — 이름에 없는 말로 걸렸으면 어느 부품이라서인지 적는다.
  for (const one of found.values()) if (!one.name.toLowerCase().includes(wanted)) one.why = where.get(one.id)
  for (const one of used.items)
    if (!found.has(one.id)) found.set(one.id, { ...toHit(one), why: where.get(one.id) ?? '적용 부품' })
  // 부품코드는 서버의 `use` 가 안 본다 — 트리에서 찾은 것 가운데 빠진 것만 하나씩 받는다.
  const rest = [...new Set(byCode)].filter((id) => !found.has(id)).slice(0, HITS)
  for (const one of await Promise.all(rest.map((id) => materialsApi.get(id))))
    found.set(one.id, { ...toHit(one), why: where.get(one.id) })
  return {
    hits: [...found.values()],
    more: named.total > named.items.length || used.total > used.items.length,
  }
}

function toHit(one: {
  id: string
  code: string
  record_name: string
  family: string
  category: string
}): Hit {
  return {
    id: one.id,
    code: one.code,
    name: one.record_name,
    group: [one.family, one.category].filter(Boolean).join(' · '),
  }
}

function Leaf({ item, picked, multi, onPick }: PickProps & { item: Named }) {
  const on = picked.has(item.id)
  return (
    <li>
      <label
        className={cn(
          'hover:bg-muted flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-sm',
          on && 'bg-muted font-medium'
        )}
      >
        <input
          type={multi ? 'checkbox' : 'radio'}
          className="accent-primary size-4 shrink-0"
          checked={on}
          onChange={() => onPick([item.id], !on)}
          // 이미 고른 재료를 다시 눌러도 다음으로 간다 — 라디오는 change 를 안 낸다.
          onClick={() => !multi && on && onPick([item.id], true)}
        />
        <span className="min-w-0 truncate" title={item.name}>
          {item.name}
        </span>
      </label>
    </li>
  )
}

function Branch({
  label,
  count,
  all,
  picked,
  multi,
  onPick,
  onOpen,
  children,
}: PickProps & {
  label: string
  count?: number
  /** 이 가지의 재료 전부 — 있어야 가지째 체크한다. */
  all?: string[]
  onOpen?: () => void
  children: React.ReactNode
}) {
  const [open, setOpen] = useState(false)
  const inside = all?.filter((id) => picked.has(id)).length ?? 0
  return (
    <li>
      <div className="hover:bg-muted flex items-center gap-1 rounded pr-2">
        <button
          type="button"
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-1 px-1 py-1 text-left text-sm"
          onClick={() => {
            if (!open) onOpen?.()
            setOpen(!open)
          }}
        >
          {open ? <ChevronDown className="size-4 shrink-0" /> : <ChevronRight className="size-4 shrink-0" />}
          <span className="truncate font-medium">{label}</span>
          {count !== undefined && <span className="text-muted-foreground text-xs">{count}</span>}
        </button>
        {multi && all && all.length > 0 && (
          <input
            type="checkbox"
            aria-label={`${label} 전체`}
            className="accent-primary size-4 shrink-0"
            checked={inside === all.length}
            ref={(node) => {
              if (node) node.indeterminate = inside > 0 && inside < all.length
            }}
            onChange={() => onPick(all, inside !== all.length)}
          />
        )}
      </div>
      {open && <ul className="ml-4 border-l pl-1">{children}</ul>}
    </li>
  )
}

/** 분류 하나 아래의 재료. **펼칠 때 받는다** — 전부 받으면 재료가 수천 종이다. */
function CategoryBranch({ item, ...pick }: PickProps & { item: Classification }) {
  const [rows, setRows] = useState<Named[] | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const load = () => {
    if (rows) return
    setError(null)
    materialsApi
      .list({ family: item.family, category: item.category, limit: MATERIAL_LIMIT })
      .then((page) => setRows(page.items.map((one) => ({ id: one.id, name: one.record_name }))))
      .catch((caught: unknown) =>
        setError(caught instanceof Error ? caught : new Error('재료를 불러오지 못했습니다.'))
      )
  }
  return (
    <Branch
      label={item.category}
      count={item.count}
      all={rows?.map((one) => one.id)}
      onOpen={load}
      {...pick}
    >
      {error && <ErrorNotice error={error} />}
      {!rows && !error && <li className="text-muted-foreground px-2 py-1 text-sm">불러오는 중…</li>}
      {rows?.map((one) => <Leaf key={one.id} item={one} {...pick} />)}
      {rows && rows.length < item.count && (
        <li className="text-muted-foreground px-2 py-1 text-xs">
          앞의 {rows.length}종만 표시 — 나머지는 검색으로 찾으세요
        </li>
      )}
    </Branch>
  )
}

function ClassTree({ items, ...pick }: PickProps & { items: Classification[] }) {
  const families = new Map<string, Classification[]>()
  for (const one of items) families.set(one.family, [...(families.get(one.family) ?? []), one])
  return (
    <ul>
      {[...families].map(([family, rows]) => (
        <Branch
          key={family}
          label={family}
          count={rows.reduce((sum, one) => sum + one.count, 0)}
          {...pick}
        >
          {rows.map((one) => (
            <CategoryBranch key={one.category} item={one} {...pick} />
          ))}
        </Branch>
      ))}
    </ul>
  )
}

function ProductTree({ tree, ...pick }: PickProps & { tree: PartTree }) {
  if (tree.products.length === 0)
    return (
      <p className="text-muted-foreground px-2 py-4 text-sm">
        적용 부품이 등록된 재료가 없습니다. 재료 화면의 「적용 부품」 이나 BOM 가져오기로 넣으면 여기
        나타납니다.
      </p>
    )
  return (
    <ul>
      {tree.products.map((product) => {
        const all = [...new Set(product.parts.flatMap((part) => part.materials.map((m) => m.id)))]
        return (
          <Branch
            key={product.product}
            label={product.product || '제품 미지정'}
            count={all.length}
            all={all}
            {...pick}
          >
            {product.parts.map((part) => (
              <Branch
                key={part.part}
                label={[part.part || '부품명 없음', ...part.part_codes].join(' · ')}
                count={part.materials.length}
                all={part.materials.map((one) => one.id)}
                {...pick}
              >
                {part.materials.map((one) => (
                  <Leaf key={one.id} item={one} {...pick} />
                ))}
              </Branch>
            ))}
          </Branch>
        )
      })}
      {tree.truncated && (
        <li className="text-muted-foreground px-2 py-1 text-xs">
          부품 줄이 많아 일부만 표시 — 나머지는 검색으로 찾으세요
        </li>
      )}
    </ul>
  )
}

function Finder(pick: PickProps) {
  const [by, setBy] = useState<'class' | 'product'>('class')
  const classes = useResource(() => materialsApi.classifications(), [])
  const parts = useResource(
    () => (by === 'product' ? easyApi.partTree() : Promise.resolve(null)),
    [by]
  )
  return (
    <Card>
      <CardHeader className="flex items-center justify-between">
        <CardTitle>찾아가기</CardTitle>
        <Segmented
          label="트리 기준"
          value={by}
          onChange={setBy}
          options={[
            { key: 'class', label: '재료 분류' },
            { key: 'product', label: '제품 › 부품' },
          ]}
        />
      </CardHeader>
      <CardContent className="max-h-[32rem] overflow-y-auto">
        <ErrorNotice error={by === 'class' ? classes.error : parts.error} />
        {by === 'class' && classes.data && <ClassTree items={classes.data} {...pick} />}
        {by === 'product' && parts.data && <ProductTree tree={parts.data} {...pick} />}
      </CardContent>
    </Card>
  )
}

export function MaterialStep({
  flow,
  purposes,
  chosen,
  go,
}: {
  flow: Flow
  purposes: Purpose[]
  chosen: MaterialPurposes[]
  go: (change: Partial<Flow>, replace?: boolean) => void
}) {
  const [text, setText] = useState(flow.q)
  const [saving, setSaving] = useState(false)
  const picked = new Set(flow.materials)

  // 상단 검색이나 뒤로가기로 주소가 바뀌면 칸도 따라간다.
  useEffect(() => setText(flow.q), [flow.q])
  useEffect(() => {
    if (text.trim() === flow.q) return
    const timer = setTimeout(() => go({ q: text.trim() }, true), 300)
    return () => clearTimeout(timer)
  })

  const found = useResource(() => findMaterials(flow.q), [flow.q])
  const hits = found.data?.hits ?? []
  const states = useResource(
    () => easyApi.readiness((found.data?.hits ?? []).map((one) => one.id)),
    [found.data]
  )
  const stateOf = new Map((states.data ?? []).map((one) => [one.material_id, one]))

  const onPick = (ids: string[], on: boolean) => {
    if (!flow.multi) {
      go({ materials: ids.slice(0, 1), step: 'purpose' })
      return
    }
    const next = on
      ? [...new Set([...flow.materials, ...ids])]
      : flow.materials.filter((id) => !ids.includes(id))
    go({ materials: next.slice(0, MATERIAL_LIMIT) }, true)
  }
  const pick: PickProps = { picked, multi: flow.multi, onPick }

  return (
    <>
      <div className="relative mb-4">
        <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2" />
        <Input
          type="search"
          autoFocus
          aria-label="재료 · 제품 · 부품 찾기"
          placeholder="재료명, 제품, 부품명, 부품코드"
          className="h-11 pl-9"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </div>
      <div className="grid items-start grid-cols-1 gap-4 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <Finder {...pick} />
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <Segmented
              label="고르는 방식"
              value={flow.multi ? 'multi' : 'one'}
              options={[
                { key: 'one', label: '하나만' },
                { key: 'multi', label: '여러 개' },
              ]}
              onChange={(key) =>
                go(key === 'multi' ? { multi: true } : { multi: false, materials: [] }, true)
              }
            />
            <span className="text-muted-foreground text-sm">
              {flow.multi
                ? '체크한 재료를 한 파일로 받습니다'
                : '재료를 누르면 사용목적으로 넘어갑니다'}
            </span>
          </div>

          {flow.multi && flow.materials.length > 0 && (
            <Card>
              <CardHeader className="flex items-center justify-between">
                <CardTitle>담은 재료 {flow.materials.length}</CardTitle>
                <Button variant="ghost" size="sm" onClick={() => go({ materials: [] }, true)}>
                  모두 비우기
                </Button>
              </CardHeader>
              <CardContent className="flex max-h-48 flex-wrap gap-2 overflow-y-auto">
                {chosen.map((one) => (
                  <span
                    key={one.material_id}
                    className="flex items-center gap-1 rounded-md border py-1 pr-1 pl-2.5"
                  >
                    {one.material_name}
                    <button
                      type="button"
                      aria-label={`${one.material_name} 빼기`}
                      className="hover:bg-muted rounded p-0.5"
                      onClick={() => onPick([one.material_id], false)}
                    >
                      <X className="size-3.5" />
                    </button>
                  </span>
                ))}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle>{flow.q ? `「${flow.q}」 검색 결과` : '최근 등록 재료'}</CardTitle>
            </CardHeader>
            <CardContent>
              <ErrorNotice error={found.error ?? states.error} />
              {found.data && hits.length === 0 && (
                <EmptyState
                  title="맞는 재료가 없습니다"
                  hint="이름의 일부만 넣거나 왼쪽 트리에서 찾아보세요."
                />
              )}
              {hits.length > 0 && (
                <Table>
                  <TableHeader>
                    <TableRow>
                      {flow.multi && <TableHead className="w-px" />}
                      <TableHead>재료</TableHead>
                      <TableHead>분류</TableHead>
                      {purposes.map((one) => (
                        <TableHead key={one.key} className="w-px text-center">
                          {one.label}
                        </TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {hits.map((one) => (
                      <TableRow
                        key={one.id}
                        className="cursor-pointer"
                        onClick={() => onPick([one.id], !picked.has(one.id))}
                      >
                        {flow.multi && (
                          <TableCell>
                            <input
                              type="checkbox"
                              aria-label={`${one.name} 담기`}
                              className="accent-primary size-4"
                              checked={picked.has(one.id)}
                              onClick={(event) => event.stopPropagation()}
                              onChange={() => onPick([one.id], !picked.has(one.id))}
                            />
                          </TableCell>
                        )}
                        <TableCell>
                          {flow.multi ? (
                            <span className="font-medium">{one.name}</span>
                          ) : (
                            <button
                              type="button"
                              className="text-left font-medium hover:underline"
                              onClick={(event) => {
                                event.stopPropagation()
                                onPick([one.id], true)
                              }}
                            >
                              {one.name}
                            </button>
                          )}
                          {one.why && (
                            <span className="text-muted-foreground block">{one.why}</span>
                          )}
                        </TableCell>
                        <TableCell>{one.group}</TableCell>
                        {purposes.map((purpose) => (
                          <TableCell key={purpose.key} className="text-center">
                            {stateOf.has(one.id) && (
                              <StateMark
                                title={purpose.label}
                                state={
                                  (stateFor(stateOf.get(one.id), purpose.key)?.state ??
                                    'none') as State
                                }
                              />
                            )}
                          </TableCell>
                        ))}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
              {found.data?.more && (
                <p className="text-muted-foreground mt-3 text-sm">
                  일부만 표시했습니다. 검색어를 더 넣으면 좁혀집니다.
                </p>
              )}
              {hits.length > 0 && <StateLegend />}
            </CardContent>
          </Card>
        </div>
      </div>

      {flow.multi && (
        <div className="bg-primary text-primary-foreground sticky bottom-0 mt-4 flex flex-wrap items-center gap-3 rounded-lg px-4 py-3">
          <span className="text-sm font-medium">재료 {flow.materials.length}종 담음</span>
          {flow.materials.length >= MATERIAL_LIMIT && (
            <span className="text-sm">한 번에 {MATERIAL_LIMIT}종까지입니다</span>
          )}
          <Button
            variant="secondary"
            className="ml-auto"
            disabled={flow.materials.length === 0}
            onClick={() => setSaving(true)}
          >
            바구니 저장
          </Button>
          <Button
            variant="secondary"
            disabled={flow.materials.length === 0}
            onClick={() => go({ step: 'purpose' })}
          >
            다음: 사용목적
            <ChevronRight />
          </Button>
        </div>
      )}
      {saving && <BasketDialog materials={flow.materials} onClose={() => setSaving(false)} />}
    </>
  )
}
