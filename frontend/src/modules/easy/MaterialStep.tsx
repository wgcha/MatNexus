/**
 * 1단계 — 재료 찾기. **검색과 트리가 같은 자리에 담는다.**
 *
 * 재료명을 아는 사람은 검색으로, 제품이나 부품만 아는 사람은 트리로 온다. 「여러 개」 에서는
 * 어디서 체크하든 담은 재료 한 목록에 쌓인다.
 *
 * 트리의 항목을 누르면 오른쪽이 그 재료 목록이 된다. 하위 분류 버튼으로도 똑같이 들어가고,
 * 어디 있는지는 주소(`at`)에 있어 뒤로가기가 한 단계 위로 간다.
 */

import { Fragment, useEffect, useRef, useState } from 'react'
import { ArrowUp, ChevronDown, ChevronRight, Search, X } from 'lucide-react'

import { MATERIAL_LIMIT, easyApi, stateFor } from '@/modules/easy/api'
import type { MaterialPurposes, PartTree, Purpose, State } from '@/modules/easy/api'
import type { Flow } from '@/modules/easy/flow'
import {
  childrenOf,
  partLabel,
  productLabel,
  productMaterials,
  useMaterialList,
  useNearEnd,
  useReadiness,
} from '@/modules/easy/materialList'
import type { Child } from '@/modules/easy/materialList'
import { BasketDialog, Segmented, StateLegend, StateMark } from '@/modules/easy/parts'
import { materialsApi } from '@/modules/materials/api'
import type { Classification } from '@/modules/materials/api'
import { EmptyState } from '@/shared/components/EmptyState'
import { ErrorNotice } from '@/shared/components/ErrorNotice'
import { Button } from '@/shared/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui/card'
import { Input } from '@/shared/components/ui/input'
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
import { cn } from '@/shared/lib/utils'

interface Named {
  id: string
  name: string
}

interface PickProps {
  picked: Set<string>
  multi: boolean
  /** 하나만: 고르면 다음으로. 여러 개: 넣거나 뺀다. */
  onPick: (ids: string[], on: boolean) => void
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

interface TreeProps extends PickProps {
  /** 지금 들어가 있는 자리(`flow.at`). */
  at: string[]
  onEnter: (at: string[]) => void
}

/**
 * 트리의 가지. **이름을 누르면 오른쪽 목록이 그 자리로 간다.** 화살표는 트리 안에서 펼치기만 한다.
 */
function Branch({
  node,
  label,
  count,
  all,
  onAll,
  leafy,
  onOpen,
  children,
  ...tree
}: TreeProps & {
  node: string[]
  label: string
  count: number
  /** 이 가지의 재료 전부 — 있어야 가지째 체크한 것을 안다. */
  all?: string[]
  /** 재료를 아직 안 받은 가지를 통째로 담는다. */
  onAll?: () => void
  /** 아래가 재료뿐인가 — 이름을 눌러도 안 펼친다. 같은 재료가 오른쪽 목록에 나온다. */
  leafy?: boolean
  onOpen?: () => void
  children: React.ReactNode
}) {
  const { at, onEnter, picked, multi, onPick } = tree
  const within = at.length >= node.length && node.every((one, i) => one === at[i])
  const here = within && at.length === node.length
  const [open, setOpen] = useState(within && !leafy)
  // 오른쪽 버튼으로 들어가도 트리가 따라 펼쳐진다.
  useEffect(() => {
    if (within && !leafy) setOpen(true)
  }, [within, leafy])
  const inside = all?.filter((id) => picked.has(id)).length ?? 0
  return (
    <li>
      <div className={cn('hover:bg-muted flex items-center rounded pr-2', here && 'bg-muted')}>
        <button
          type="button"
          aria-expanded={open}
          aria-label={`${label} 펼치기`}
          className="shrink-0 p-1.5"
          onClick={() => {
            if (!open) onOpen?.()
            setOpen(!open)
          }}
        >
          {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
        </button>
        <button
          type="button"
          aria-current={here || undefined}
          className="flex min-w-0 flex-1 items-center gap-1.5 py-1.5 text-left text-sm"
          onClick={() => onEnter(node)}
        >
          <span className={cn('truncate', here ? 'font-semibold' : 'font-medium')} title={label}>
            {label}
          </span>
          <span className="text-muted-foreground text-xs">{count}</span>
        </button>
        {multi && (onAll || (all && all.length > 0)) && (
          <input
            type="checkbox"
            aria-label={`${label} 전체`}
            className="accent-primary size-4 shrink-0"
            checked={!!all && inside === all.length}
            ref={(box) => {
              if (box) box.indeterminate = inside > 0 && inside < (all?.length ?? 0)
            }}
            onChange={() => (all ? onPick(all, inside !== all.length) : onAll?.())}
          />
        )}
      </div>
      {open && <ul className="ml-4 border-l pl-1">{children}</ul>}
    </li>
  )
}

/** 분류 하나 아래의 재료. **펼치거나 통째로 담을 때 받는다** — 전부 받으면 재료가 수천 종이다. */
function CategoryBranch({ item, ...tree }: TreeProps & { item: Classification }) {
  const [rows, setRows] = useState<Named[] | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const load = async (): Promise<Named[]> => {
    if (rows) return rows
    setError(null)
    try {
      const page = await materialsApi.list({
        family: item.family,
        category: item.category,
        limit: MATERIAL_LIMIT,
      })
      const got = page.items.map((one) => ({ id: one.id, name: one.record_name }))
      setRows(got)
      return got
    } catch (caught) {
      setError(caught instanceof Error ? caught : new Error('재료를 불러오지 못했습니다.'))
      return []
    }
  }
  return (
    <>
      <Branch
        node={['class', item.family, item.category]}
        label={item.category}
        count={item.count}
        all={rows?.map((one) => one.id)}
        onAll={() =>
          void load().then((got) => got.length > 0 && tree.onPick(got.map((one) => one.id), true))
        }
        leafy
        onOpen={() => void load()}
        {...tree}
      >
        {!rows && !error && <li className="text-muted-foreground px-2 py-1 text-sm">불러오는 중…</li>}
        {rows?.map((one) => <Leaf key={one.id} item={one} {...tree} />)}
        {rows && rows.length < item.count && (
          <li className="text-muted-foreground px-2 py-1 text-xs">
            앞의 {rows.length}종만 표시 — 이름을 누르면 오른쪽에 전부 나옵니다
          </li>
        )}
      </Branch>
      {error && (
        <li>
          <ErrorNotice error={error} />
        </li>
      )}
    </>
  )
}

function ClassTree({ items, ...tree }: TreeProps & { items: Classification[] }) {
  return (
    <ul>
      {childrenOf(['class'], items, null).map((family) => (
        <Branch
          key={family.label}
          node={family.at}
          label={family.label}
          count={family.count}
          {...tree}
        >
          {items
            .filter((one) => one.family === family.at[1])
            .map((one) => (
              <CategoryBranch key={one.category} item={one} {...tree} />
            ))}
        </Branch>
      ))}
    </ul>
  )
}

function ProductTree({ parts, ...tree }: TreeProps & { parts: PartTree }) {
  if (parts.products.length === 0)
    return (
      <p className="text-muted-foreground px-2 py-4 text-sm">
        적용 부품이 등록된 재료가 없습니다. 재료 화면의 「적용 부품」 이나 BOM 가져오기로 넣으면 여기
        나타납니다.
      </p>
    )
  return (
    <ul>
      {parts.products.map((product) => {
        const all = productMaterials(parts, product.product).map((one) => one.id)
        return (
          <Branch
            key={product.product}
            node={['product', product.product]}
            label={productLabel(product.product)}
            count={all.length}
            all={all}
            {...tree}
          >
            {product.parts.map((part) => (
              <Branch
                key={part.part}
                node={['product', product.product, part.part]}
                label={partLabel(part)}
                count={part.materials.length}
                all={part.materials.map((one) => one.id)}
                leafy
                {...tree}
              >
                {part.materials.map((one) => (
                  <Leaf key={one.id} item={one} {...tree} />
                ))}
              </Branch>
            ))}
          </Branch>
        )
      })}
      {parts.truncated && (
        <li className="text-muted-foreground px-2 py-1 text-xs">
          부품 줄이 많아 일부만 표시 — 나머지는 검색으로 찾으세요
        </li>
      )}
    </ul>
  )
}

/** 지금 어디에 들어와 있나 — 윗단계를 누르면 한 번에 거기로 — 와, 한 단계 더 들어갈 버튼. */
function Drill({
  at,
  trail,
  inner,
  onEnter,
}: {
  at: string[]
  trail: { at: string[]; label: string }[]
  inner: Child[]
  onEnter: (at: string[]) => void
}) {
  return (
    <>
      {trail.length > 1 && (
        <nav aria-label="고른 자리" className="mb-3 flex flex-wrap items-center gap-1 text-sm">
          <Button
            variant="outline"
            size="lg"
            className="mr-1"
            onClick={() => onEnter(at.slice(0, -1))}
          >
            <ArrowUp />
            위로
          </Button>
          {trail.map((one, i) => (
            <Fragment key={one.at.join('\n')}>
              {i > 0 && <ChevronRight className="text-muted-foreground size-4" />}
              {i < trail.length - 1 ? (
                <Button variant="ghost" size="lg" onClick={() => onEnter(one.at)}>
                  {one.label}
                </Button>
              ) : (
                <span aria-current="true" className="px-2.5 font-medium">
                  {one.label}
                </span>
              )}
            </Fragment>
          ))}
        </nav>
      )}
      {inner.length > 0 && (
        <div
          role="group"
          aria-label="하위 분류"
          className="mb-4 flex max-h-40 flex-wrap gap-2 overflow-y-auto"
        >
          {inner.map((one) => (
            <Button
              key={one.at.join('\n')}
              variant="outline"
              className="h-10 max-w-full px-3.5"
              onClick={() => onEnter(one.at)}
            >
              <span className="truncate">{one.label}</span>
              <span className="text-muted-foreground tabular-nums">{one.count}</span>
            </Button>
          ))}
        </div>
      )}
    </>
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
    // 검색은 늘 전체에서 — 분류 안에 든 채로 찾으면 다른 분류의 재료가 없는 것처럼 보인다.
    const timer = setTimeout(() => go({ q: text.trim(), at: flow.at.slice(0, 1) }, true), 300)
    return () => clearTimeout(timer)
  })

  const by = flow.at[0] === 'product' ? 'product' : 'class'
  const classes = useResource(() => materialsApi.classifications(), [])
  const parts = useResource(
    () => (by === 'product' ? easyApi.partTree() : Promise.resolve(null)),
    [by]
  )
  const listing = useRef<HTMLDivElement>(null)
  const list = useMaterialList(flow, parts.data, listing)
  const { hits, total, more } = list
  const { states, error: stateError } = useReadiness(hits)
  const end = useRef<HTMLDivElement>(null)
  const rest = hits.length > 0 && list.next !== null
  useNearEnd(end, hits.length, rest && !list.error, more)

  const onEnter = (at: string[]) => {
    setText('')
    go({ at, q: '' })
  }
  // 이름을 붙이려고 윗단계의 버튼에서 찾는다 — 부품은 코드까지 붙은 이름이다.
  const trail = flow.at.map((name, i) => {
    const at = flow.at.slice(0, i + 1)
    if (i === 0) return { at, label: '전체' }
    const said = childrenOf(flow.at.slice(0, i), classes.data, parts.data).find(
      (one) => one.at[i] === name
    )
    return { at, label: said?.label ?? name }
  })
  const inside = !flow.q && flow.at.length > 1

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
        <Card className="lg:sticky lg:top-0">
          <CardHeader className="flex items-center justify-between">
            <CardTitle>찾아가기</CardTitle>
            <Segmented
              label="트리 기준"
              value={by}
              onChange={(key) => go({ at: [key] }, true)}
              options={[
                { key: 'class', label: '재료 분류' },
                { key: 'product', label: '제품 › 부품' },
              ]}
            />
          </CardHeader>
          <CardContent className="max-h-[32rem] overflow-y-auto">
            <ErrorNotice error={by === 'class' ? classes.error : parts.error} />
            {by === 'class' && classes.data && (
              <ClassTree items={classes.data} at={flow.at} onEnter={onEnter} {...pick} />
            )}
            {by === 'product' && parts.data && (
              <ProductTree parts={parts.data} at={flow.at} onEnter={onEnter} {...pick} />
            )}
          </CardContent>
        </Card>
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

          <Card ref={listing}>
            <CardHeader>
              <CardTitle>
                {flow.q
                  ? `「${flow.q}」 검색 결과`
                  : inside
                    ? trail[trail.length - 1].label
                    : '최근 등록 재료'}
                {total !== null && (
                  <span className="text-muted-foreground ml-2 text-sm font-normal">
                    전체 {total.toLocaleString()}종
                  </span>
                )}
              </CardTitle>
            </CardHeader>
            <CardContent className="min-h-96">
              {!flow.q && (
                <Drill
                  at={flow.at}
                  trail={trail}
                  inner={childrenOf(flow.at, classes.data, parts.data)}
                  onEnter={onEnter}
                />
              )}
              <ErrorNotice error={stateError} />
              {total !== null && hits.length === 0 && (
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
                            {states.has(one.id) && (
                              <StateMark
                                title={purpose.label}
                                state={
                                  (stateFor(states.get(one.id), purpose.key)?.state ??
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
              <ErrorNotice error={list.error} className="mt-3" />
              {total === null && !list.error && <Skeleton className="h-64 w-full" />}
              {/* 내리면 저절로 이어진다. 버튼은 실패했을 때와 자동으로 못 잇는 브라우저의 길이다. */}
              {(rest || list.error) && (
                <div ref={end} className="flex items-center justify-center gap-3 py-4 text-sm">
                  {total !== null && (
                    <span className="text-muted-foreground tabular-nums">
                      {hits.length.toLocaleString()} / {total.toLocaleString()}종
                    </span>
                  )}
                  <Button variant="outline" size="lg" onClick={more}>
                    {list.error ? '다시 시도' : '더 보기'}
                  </Button>
                </div>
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
