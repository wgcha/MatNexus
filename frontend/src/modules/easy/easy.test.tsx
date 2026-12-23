/**
 * 일반 모드 — **조용히 틀리는 자리**만 본다: 모자란 카드를 맞는 카드로 내미는 것, 카드 없는
 * 재료가 말없이 빠지는 것, 요청에 엉뚱한 물성이 적히는 것.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import EasyCardsPage from '@/modules/easy/EasyCardsPage'
import { isStale } from '@/modules/easy/EasyHomePage'
import EasyRequestNewPage, { requestItems } from '@/modules/easy/EasyRequestNewPage'
import { pickFormat, shortfall, stateFor } from '@/modules/easy/api'
import type { SolverState } from '@/modules/easy/api'
import { DROP, format, material } from '@/modules/easy/fixtures'

const get = vi.fn()
const post = vi.fn()

vi.mock('@/shared/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/client')>()),
  api: { get: (path: string) => get(path), post: (path: string, body: unknown) => post(path, body) },
}))
vi.mock('@/shared/auth/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', is_system_admin: false, memberships: [] } }),
}))

const UNITS = [{ key: 'mm_n_tonne', label: 'mm · N · tonne', declaration: '', is_default: true }]
const ready = material('a', 'ready', [format('dyna_rate', 'full', '1'), format('dyna', 'basic', '1')])
const basic = material('b', 'basic', [format('dyna_rate', 'full', null), format('dyna', 'basic', '2')])
const none = material('c', 'none', [format('dyna_rate', 'full', null), format('dyna', 'basic', null)])
const book = material('d', 'none', [format('dyna_rate', 'full', null)], 'cat1')
let rows = [ready, basic, none, book]

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  rows = [ready, basic, none, book]
  get.mockImplementation((path: string) => {
    if (path === '/fitting/purposes') return Promise.resolve([DROP])
    if (path === '/fitting/unit-systems') return Promise.resolve(UNITS)
    if (path === '/workspaces/options')
      return Promise.resolve([{ slug: 'lab', name: '시험랩', path: '시험랩', depth: 0 }])
    if (path.endsWith('/samples')) return Promise.resolve([{ id: 's1' }])
    return Promise.reject(new Error(`모르는 주소 ${path}`))
  })
  post.mockImplementation((path: string, body: { material_ids?: string[] }) => {
    if (path === '/fitting/purpose-readiness')
      return Promise.resolve(rows.filter((one) => body.material_ids?.includes(one.material_id)))
    if (path === '/fitting/decks/bom')
      return Promise.resolve({
        text: '*KEYWORD',
        filename: 'deck.k',
        skipped: [],
        fallbacks: [],
        notes: [],
        card_count: 2,
        literature_count: 1,
      })
    if (path === '/commissions') return Promise.resolve({ id: 'c1' })
    return Promise.reject(new Error(`모르는 주소 ${path}`))
  })
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
})

const page = (element: React.ReactNode, at: string) =>
  render(<MemoryRouter initialEntries={[at]}>{element}</MemoryRouter>)

const solver = (row: typeof ready) => stateFor(row, 'drop', 'dyna') as SolverState

describe('고르기', () => {
  it('목적에 맞는 형식을 먼저, 없으면 기본을 권한다', () => {
    expect(pickFormat(solver(ready))?.key).toBe('dyna_rate')
    expect(pickFormat(solver(basic))?.key).toBe('dyna')
    expect(pickFormat(solver(none))).toBeUndefined()
  })

  it('모자란 것은 목적에 맞는 형식 가운데 가장 가까운 것으로 센다', () => {
    const far = format('dyna_jc', 'full', null)
    far.missing = [...far.missing, { label: '열물성', tests: [], has_data: false }]
    const row = material('x', 'none', [far, format('dyna_rate', 'full', null)])
    expect(shortfall(solver(row)).map((one) => one.label)).toEqual(['속도별 소성 표'])
  })

  it('받은 형식의 카드가 바뀌면 새 카드가 있다고 말한다', () => {
    const pull = (card: string) => ({
      at: '',
      label: '',
      shown: '',
      purpose: 'drop',
      solver: 'dyna',
      materials: ['a'],
      cards: [{ material_id: 'a', format: 'dyna_rate', card_id: card }],
    })
    const now = new Map([['a', ready]])
    expect(isStale(pull('1'), now)).toBe(false)
    expect(isStale(pull('옛것'), now)).toBe(true)
    expect(isStale(pull('옛것'), new Map())).toBe(false)
  })
})

describe('카드 받기', () => {
  it('카드가 없으면 모자란 물성과 요청으로 가는 길을 보인다', async () => {
    page(<EasyCardsPage />, '/easy/cards?step=card&m=c&purpose=drop&solver=dyna')
    expect(await screen.findByText('속도별 소성 표')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '물성카드 요청' })).toHaveAttribute(
      'href',
      '/easy/requests/new?m=c&purpose=drop&solver=dyna'
    )
  })

  it('여러 재료 — 카드 · 문헌만 보내고, 빠지는 재료는 받기 전에 말한다', async () => {
    page(<EasyCardsPage />, '/easy/cards?step=card&m=a,b,c,d&purpose=drop&solver=dyna')
    expect(await screen.findByText('카드 없음 — 빠짐')).toBeInTheDocument()
    const button = await screen.findByRole('button', { name: /3종 한 파일로 받기/ })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    expect(await screen.findByText(/사내 카드 2종 · 문헌 1종/)).toBeInTheDocument()
    const body = post.mock.calls.find(([path]) => path === '/fitting/decks/bom')![1]
    expect(body).toMatchObject({ format: 'dyna_rate', units: 'mm_n_tonne' })
    expect(
      body.rows.map((one: Record<string, unknown>) => [
        one.mid,
        one.card_id,
        one.format,
        one.catalog_material_id,
      ])
    ).toEqual([
      [1001, '1', 'dyna_rate', null],
      [1002, '2', 'dyna', null],
      [1004, null, null, 'cat1'],
    ])
  })

  it('MID 가 겹치면 받지 못한다', async () => {
    page(<EasyCardsPage />, '/easy/cards?step=card&m=a,b&purpose=drop&solver=dyna')
    fireEvent.change(await screen.findByLabelText('재료 b MID'), { target: { value: '1001' } })
    expect(await screen.findByText(/겹치지 않는/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /한 파일로 받기/ })).toBeDisabled()
  })
})

describe('요청', () => {
  it('여러 재료면 재료 이름을 붙이고, 50 줄을 넘으면 줄이되 말없이 자르지 않는다', () => {
    expect(requestItems([basic, none], DROP, 'dyna')).toEqual([
      '재료 b: 속도별 소성 표',
      '재료 c: 속도별 소성 표',
    ])
    const many = Array.from({ length: 60 }, (_, i) => material(`${i}`, 'none', []))
    const lines = requestItems(many, DROP, 'dyna')
    expect(lines).toHaveLength(50)
    expect(lines[49]).toContain('그 밖의 재료 11종')
  })

  it('시료가 하나뿐이면 그 시료로 의뢰를 낸다', async () => {
    page(<EasyRequestNewPage />, '/easy/requests/new?m=c&purpose=drop&solver=dyna')
    await screen.findByText('재료 c')
    await screen.findByText('속도별 소성 표')
    await screen.findByRole('option', { name: '시험랩' })
    const send = screen.getByRole('button', { name: '요청 보내기' })
    expect(send).toBeDisabled()
    fireEvent.change(screen.getByLabelText('받는 부서'), { target: { value: 'lab' } })
    fireEvent.click(send)
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/commissions',
        expect.objectContaining({
          title: '재료 c · 낙하 · 충격 · LS-DYNA',
          sample_id: 's1',
          material_hint: null,
          lab_workspace_slug: 'lab',
          items: [{ property_hint: '속도별 소성 표', count: 1 }],
          submit: true,
        })
      )
    )
  })
})
