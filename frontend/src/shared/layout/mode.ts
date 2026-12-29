/**
 * 지금 어느 수준으로 쓰는가 — 일반 · 고급 · 관리(ADR 0097).
 *
 * **기존 화면은 전부 「고급」 이다.** 일반은 그 앞에 세운 좁은 길(`/easy`)이고, 관리는
 * 권한자가 매일 보는 메뉴만 모은 것이다. 모드는 권한이 아니다 — 주소를 직접 열면 어느
 * 모드에서든 그 화면이 열리고, 막는 것은 여전히 서버다.
 *
 * `realm.ts` 와 같은 방식이다: **주소가 정하고, 공용 화면에서만 마지막 선택을 쓴다.**
 * 가이드를 보러 갔다가 메뉴가 바뀌어 있으면 「내가 어디 있었더라」 를 묻게 된다.
 */

import { useLocation } from 'react-router-dom'

import { useAuth } from '@/shared/auth/AuthContext'
import { isAnyManager, isDataSteward } from '@/shared/auth/roles'

export type UiMode = 'easy' | 'advanced' | 'manage'

export const MODE_STORAGE_KEY = 'mnx.mode'

export const MODES: Record<UiMode, { label: string; hint: string; home: string }> = {
  easy: { label: '일반', hint: '재료를 찾아 해석용 물성카드를 받습니다', home: '/easy' },
  advanced: { label: '고급', hint: '시험 · 처리 · 카드 만들기까지 전체 메뉴', home: '/' },
  manage: { label: '관리', hint: '요청 접수 · 승인 · 데이터 체계 · 시스템', home: '/manage/requests' },
}

/** 어느 모드에서 열어도 되는 화면 — 메뉴를 바꾸지 않는다. */
const SHARED_PATHS = [
  /^\/guide(\/|$)/,
  /^\/notices(\/|$)/,
  /^\/voc(\/|$)/,
  /^\/notifications$/,
  /^\/me$/,
  // 의뢰 한 건. 「내 요청」 이 여기로 보낸다 — 목록(`/commissions`)은 고급의 것이다.
  /^\/commissions\/(?!new$)[^/]+$/,
]

export function modeOf(pathname: string, stored: UiMode | null, canManage: boolean): UiMode {
  if (pathname === '/easy' || pathname.startsWith('/easy/')) return 'easy'
  if (pathname.startsWith('/manage/')) return canManage ? 'manage' : 'advanced'
  // 관리 메뉴의 항목은 기존 화면으로 간다(`/cards?asked=1`, `/settings/…`). 누를 때마다
  // 고급으로 튀면 관리 메뉴를 쓸 수가 없다.
  if (stored === 'manage' && canManage) return 'manage'
  if (stored !== 'advanced' && SHARED_PATHS.some((one) => one.test(pathname))) return 'easy'
  return 'advanced'
}

export function readStoredMode(): UiMode | null {
  try {
    const raw = window.localStorage.getItem(MODE_STORAGE_KEY)
    return raw === 'easy' || raw === 'advanced' || raw === 'manage' ? raw : null
  } catch {
    // 저장을 막은 브라우저. 기억 못 할 뿐 화면은 멀쩡해야 한다.
    return null
  }
}

export function rememberMode(mode: UiMode): void {
  try {
    window.localStorage.setItem(MODE_STORAGE_KEY, mode)
  } catch {
    // 위와 같다.
  }
}

export function useMode(): { mode: UiMode; canManage: boolean } {
  const { user } = useAuth()
  const { pathname } = useLocation()
  const canManage = isAnyManager(user) || isDataSteward(user)
  return { mode: modeOf(pathname, readStoredMode(), canManage), canManage }
}
