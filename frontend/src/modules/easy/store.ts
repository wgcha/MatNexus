/**
 * 최근 받은 카드 · 바구니 — **이 브라우저에만 둔다**(ADR 0097).
 *
 * 서버에 두려면 표와 마이그레이션이 필요하다. 이 UI 는 아직 써 보는 단계라, 원래 버전으로
 * 돌아가도 DB 가 그대로여야 한다. 계정마다 칸을 나눈다 — 한 PC 를 여럿이 쓴다.
 */

import { useCallback, useState } from 'react'

import { useAuth } from '@/shared/auth/AuthContext'

/** 받은 것 하나. `cards` 는 재료마다 어느 카드였나 — 새 카드가 나왔는지 견준다. */
export interface RecentPull {
  at: string
  label: string
  purpose: string
  solver: string
  /** 솔버 이름까지 적어 둔 것 — 목적 표가 바뀌어도 기록은 읽힌다. */
  shown: string
  cards: { material_id: string; format: string; card_id: string }[]
  materials: string[]
  /** 시험데이터를 골라 만든 카드 — 다시 열 때 같은 것이 서야 한다. 옛 기록에는 없다. */
  chosen?: string[]
}

export interface Basket {
  id: string
  name: string
  materials: string[]
  at: string
}

const RECENT_MAX = 20

function read<T>(key: string): T[] {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(key) ?? '[]')
    return Array.isArray(raw) ? (raw as T[]) : []
  } catch {
    return []
  }
}

function useStored<T>(name: string) {
  const { user } = useAuth()
  const key = `mnx.easy.${name}.${user?.id ?? 'anonymous'}`
  const [items, setItems] = useState<T[]>(() => read<T>(key))
  const change = useCallback(
    (next: (now: T[]) => T[]) => {
      // 다른 탭이 그 사이 적은 것을 지우지 않으려고 저장소에서 다시 읽는다.
      const made = next(read<T>(key))
      try {
        window.localStorage.setItem(key, JSON.stringify(made))
      } catch {
        // 저장이 막힌 브라우저 — 이번 방문 동안은 화면 상태로 이어진다.
      }
      setItems(made)
    },
    [key]
  )
  return [items, change] as const
}

export function useRecent() {
  const [recent, change] = useStored<RecentPull>('recent')
  const add = (one: RecentPull) =>
    change((now) =>
      [
        one,
        // 같은 재료 · 목적 · 솔버를 다시 받으면 위로 올린다 — 줄만 늘면 못 찾는다.
        ...now.filter(
          (old) =>
            old.purpose !== one.purpose ||
            old.solver !== one.solver ||
            old.materials.join() !== one.materials.join() ||
            // 하위 · 상위를 나란히 받아 둔 것은 서로 다른 줄이다.
            (old.chosen ?? []).join() !== (one.chosen ?? []).join()
        ),
      ].slice(0, RECENT_MAX)
    )
  return { recent, add }
}

export function useBaskets() {
  const [baskets, change] = useStored<Basket>('baskets')
  return {
    baskets,
    /** 같은 이름이 있으면 거기에 더한다. */
    put: (name: string, materials: string[]) =>
      change((now) => {
        const old = now.find((one) => one.name === name)
        const made: Basket = {
          id: old?.id ?? `${Date.now()}`,
          name,
          materials: [...new Set([...(old?.materials ?? []), ...materials])],
          at: new Date().toISOString(),
        }
        return [made, ...now.filter((one) => one.id !== made.id)]
      }),
    remove: (id: string) => change((now) => now.filter((one) => one.id !== id)),
  }
}

/** 마지막에 고른 값(단위계 · 받는 부서). 매번 같은 것을 다시 고르게 하지 않는다. */
export function useRemembered(name: string) {
  const [stored, change] = useStored<string>(name)
  return [stored[0] ?? null, (value: string) => change(() => [value])] as const
}
