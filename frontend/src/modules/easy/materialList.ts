/**
 * 재료 찾기의 오른쪽 목록 — **내리면 이어서 받는다.**
 *
 * 트리에서 들어간 자리(`flow.at`)나 검색어가 바뀌면 처음부터 다시 받는다. 다음 단계에 갔다가
 * 돌아오거나 뒤로가기로 오면 **받아 둔 데까지와 보던 자리를 그대로** 세운다 — 수백 줄을 내려가
 * 재료 하나를 보고 돌아왔는데 맨 위면 다시 찾아야 한다.
 */

import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { useNavigationType } from 'react-router-dom'

import { MATERIAL_LIMIT, easyApi } from '@/modules/easy/api'
import type { MaterialPurposes, PartTree } from '@/modules/easy/api'
import type { Flow } from '@/modules/easy/flow'
import { materialsApi } from '@/modules/materials/api'
import type { Classification } from '@/modules/materials/api'

/** 한 번에 이어 받는 수. */
export const PAGE = 50

export interface Hit {
  id: string
  name: string
  group: string
  /** 이름이 아니라 제품 · 부품으로 걸렸으면 그 까닭. */
  why?: string
}

interface View {
  key: string
  hits: Hit[]
  /** 전체 수 — 첫 쪽이 오기 전에는 모른다. */
  total: number | null
  /** 다음에 받을 자리. 다 받았으면 null. */
  next: number | null
  error: Error | null
}

type Chunk = Pick<View, 'hits' | 'total' | 'next'>

const toHit = (one: { id: string; name: string; family: string; category: string }): Hit => ({
  id: one.id,
  name: one.name,
  group: [one.family, one.category].filter(Boolean).join(' · '),
})

export const productLabel = (name: string) => name || '제품 미지정'
export const partLabel = (part: PartTree['products'][number]['parts'][number]) =>
  [part.part || '부품명 없음', ...part.part_codes].join(' · ')

/** 제품(과 부품) 아래의 재료 — 한 재료가 여러 부품에 서도 한 번만. */
export function productMaterials(tree: PartTree, product: string, part?: string) {
  const parts = tree.products.find((one) => one.product === product)?.parts ?? []
  const found = parts
    .filter((one) => part === undefined || one.part === part)
    .flatMap((one) => one.materials)
  return [...new Map(found.map((one) => [one.id, one])).values()]
}

export interface Child {
  at: string[]
  label: string
  count: number
}

/** 이 자리에서 한 단계 더 들어갈 곳과 그 수. 끝이면 비어 있다. */
export function childrenOf(
  at: string[],
  classes: Classification[] | null,
  tree: PartTree | null
): Child[] {
  const [by = 'class', first] = at
  if (at.length > 2) return []
  if (by === 'product') {
    if (!tree) return []
    if (first === undefined)
      return tree.products.map((one) => ({
        at: [by, one.product],
        label: productLabel(one.product),
        count: productMaterials(tree, one.product).length,
      }))
    return (tree.products.find((one) => one.product === first)?.parts ?? []).map((one) => ({
      at: [by, first, one.part],
      label: partLabel(one),
      count: one.materials.length,
    }))
  }
  if (first !== undefined)
    return (classes ?? [])
      .filter((one) => one.family === first)
      .map((one) => ({ at: [by, first, one.category], label: one.category, count: one.count }))
  const families = new Map<string, number>()
  for (const one of classes ?? []) families.set(one.family, (families.get(one.family) ?? 0) + one.count)
  return [...families].map(([family, count]) => ({ at: [by, family], label: family, count }))
}

async function byQuery(q: string, offset: number, have: Hit[]): Promise<Chunk> {
  const [page, tree] = await Promise.all([
    materialsApi.list({ q, limit: PAGE, offset }),
    easyApi.partTree(),
  ])
  const wanted = q.toLowerCase()
  const where = new Map<string, string>()
  const byCode = new Map<string, Hit>()
  for (const product of tree.products)
    for (const part of product.parts) {
      const code = part.part_codes.find((one) => one.toLowerCase().includes(wanted))
      if (!code && ![product.product, part.part].some((one) => one.toLowerCase().includes(wanted)))
        continue
      const why = [product.product, part.part, code].filter(Boolean).join(' · ')
      for (const one of part.materials) {
        if (!where.has(one.id)) where.set(one.id, why)
        if (code && !byCode.has(one.id)) byCode.set(one.id, { ...toHit(one), why })
      }
    }
  // `q` 는 용도도 본다 — 이름에 없는 말로 걸렸으면 어느 부품이라서인지 적는다.
  const hits: Hit[] = page.items.map((one) => ({
    ...toHit({ ...one, name: one.record_name }),
    why: one.record_name.toLowerCase().includes(wanted) ? undefined : where.get(one.id),
  }))
  const next = offset + page.items.length
  if (page.items.length > 0 && next < page.total) return { hits, total: page.total, next }
  // 부품코드는 서버의 `q` 가 안 본다 — 트리에서 찾은 것 가운데 빠진 것을 끝에 붙인다.
  const seen = new Set([...have, ...hits].map((one) => one.id))
  const rest = [...byCode.values()].filter((one) => !seen.has(one.id))
  return { hits: [...hits, ...rest], total: page.total + rest.length, next: null }
}

async function fetchChunk(
  q: string,
  at: string[],
  tree: PartTree | null,
  offset: number,
  have: Hit[]
): Promise<Chunk> {
  if (q) return byQuery(q, offset, have)
  const [by, first, second] = at
  if (by === 'product' && first !== undefined) {
    const all = tree ? productMaterials(tree, first, second) : []
    const next = offset + PAGE
    return {
      hits: all.slice(offset, next).map(toHit),
      total: all.length,
      next: next < all.length ? next : null,
    }
  }
  const page = await materialsApi.list({
    limit: PAGE,
    offset,
    // 고른 분류 안에서는 이름순 — 찾는 이름이 어디쯤인지 짐작이 된다. 처음 화면은 최근 등록순.
    ...(first !== undefined && {
      family: first,
      category: second,
      sort: 'record_name',
      desc: false,
    }),
  })
  const next = offset + page.items.length
  return {
    hits: page.items.map((one) => toHit({ ...one, name: one.record_name })),
    total: page.total,
    next: page.items.length > 0 && next < page.total ? next : null,
  }
}

const views = new Map<string, View>()
const scrolls = new Map<string, number>()

/** 카드 받기를 새로 열 때 부른다 — 지난번에 보던 자리와 옛 목록으로 열리지 않게. */
export function forgetLists(): void {
  views.clear()
  scrolls.clear()
}

const scroller = (node: HTMLElement | null) => node?.closest('main') ?? null

/** `box` 는 목록이 든 아무 요소 — 스크롤 상자(`<main>`)를 거기서 찾는다. */
export function useMaterialList(
  flow: Pick<Flow, 'q' | 'at'>,
  tree: PartTree | null,
  box: RefObject<HTMLElement | null>
) {
  const { q, at } = flow
  const inside = !q && at.length > 1
  const key = JSON.stringify(q ? [q] : inside ? ['', ...at] : [])
  const back = useNavigationType() === 'POP'
  const fresh = (): View => ({ key, hits: [], total: null, next: 0, error: null })
  const [view, setView] = useState<View>(() => views.get(key) ?? fresh())
  const asking = useRef<string | null>(null)
  if (view.key !== key) setView((back && views.get(key)) || fresh())

  // 제품 › 부품 목록은 트리에서 나온다 — 트리가 오기 전에는 0종이라고 말하지 않는다.
  const waiting = inside && at[0] === 'product' && !tree

  const more = () => {
    const from = view.next
    if (waiting || from === null || view.key !== key) return
    const mine = `${key}@${from}`
    if (asking.current === mine) return
    asking.current = mine
    const settle = (change: (now: View) => View) => {
      if (asking.current === mine) asking.current = null
      // 그새 다른 자리로 갔으면 버린다.
      setView((now) => (now.key === key && now.next === from ? change(now) : now))
    }
    if (view.error) setView({ ...view, error: null })
    fetchChunk(q, at, tree, from, view.hits)
      .then((chunk) =>
        settle((now) => {
          // 받는 사이 재료가 등록되면 자리가 밀려 같은 재료가 다시 온다.
          const seen = new Set(now.hits.map((one) => one.id))
          return {
            ...now,
            ...chunk,
            error: null,
            hits: [...now.hits, ...chunk.hits.filter((one) => !seen.has(one.id))],
          }
        })
      )
      .catch((caught: unknown) =>
        settle((now) => ({
          ...now,
          error: caught instanceof Error ? caught : new Error('재료를 불러오지 못했습니다.'),
        }))
      )
  }

  const first = view.key === key && view.next === 0 && !view.error && !waiting
  useEffect(() => {
    if (first) more()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [first, key])

  useEffect(() => {
    if (view.total !== null) views.set(view.key, view)
  }, [view])

  useLayoutEffect(() => {
    const main = scroller(box.current)
    if (!main) return
    if (view.total !== null) main.scrollTop = scrolls.get(key) ?? 0
    else if (box.current && inside) {
      // 목록을 한참 내린 채 다른 항목을 골랐거나 좁은 화면이라 목록이 트리 아래면, 목록 머리를 보인다.
      const from = box.current.getBoundingClientRect().top - main.getBoundingClientRect().top
      if (from < 0 || from > main.clientHeight * 0.6) box.current.scrollIntoView({ block: 'start' })
    }
    const keep = () => scrolls.set(key, main.scrollTop)
    main.addEventListener('scroll', keep, { passive: true })
    return () => main.removeEventListener('scroll', keep)
    // 자리가 바뀔 때만 — 이어 받을 때마다 옮기면 읽던 줄이 튄다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, box])

  return { ...view, more }
}

/** 보이는 재료의 목적별 준비 상태 — 이어 받은 만큼만 더 묻는다. */
export function useReadiness(hits: Hit[]) {
  const [states, setStates] = useState(() => new Map<string, MaterialPurposes>())
  const [error, setError] = useState<Error | null>(null)
  const asked = useRef(new Set<string>())
  useEffect(() => {
    const missing = hits.map((one) => one.id).filter((id) => !asked.current.has(id))
    for (let start = 0; start < missing.length; start += MATERIAL_LIMIT) {
      const ids = missing.slice(start, start + MATERIAL_LIMIT)
      for (const id of ids) asked.current.add(id)
      easyApi
        .readiness(ids)
        .then((rows) => {
          setStates((now) => new Map([...now, ...rows.map((one) => [one.material_id, one] as const)]))
          setError(null)
        })
        .catch((caught: unknown) => {
          for (const id of ids) asked.current.delete(id)
          setError(caught instanceof Error ? caught : new Error('카드 상태를 불러오지 못했습니다.'))
        })
    }
  }, [hits])
  return { states, error }
}

/** 끝이 가까워지면 부른다. 화면이 넓어 한 쪽으로 안 차면 찰 때까지 잇는다(`count` 가 바뀔 때마다 다시 본다). */
export function useNearEnd(
  node: RefObject<HTMLElement | null>,
  count: number,
  active: boolean,
  run: () => void
) {
  const latest = useRef(run)
  useEffect(() => {
    latest.current = run
  })
  useEffect(() => {
    if (!active || !node.current || typeof IntersectionObserver === 'undefined') return
    const watch = new IntersectionObserver(
      (seen) => seen.some((one) => one.isIntersecting) && latest.current(),
      { root: scroller(node.current), rootMargin: '0px 0px 600px 0px' }
    )
    watch.observe(node.current)
    return () => watch.disconnect()
  }, [node, count, active])
}
