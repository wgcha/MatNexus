/**
 * 시험데이터 단계 — 조용히 틀리는 자리: 권하는 것과 다른 시험이 기본으로 서는 것, 고른 카드가
 * 주소에서 빠지는 것, 못 쓰는 카드를 말없이 기존 카드로 바꾸는 것, 채택 전 시험이 채택한 것에 섞이는 것.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/shared/api/client'
import EasyCardsPage from '@/modules/easy/EasyCardsPage'
import type { MaterialPurposes, TestData } from '@/modules/easy/api'
import EasyRequestNewPage from '@/modules/easy/EasyRequestNewPage'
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

const run = (id: string, adopted = true) => ({ id, code: `T-${id}`, name: `시험 ${id}`, adopted })
const STATS: TestData['sources'][number]['stats'] = [
  { key: 'mean', label: '평균' },
  { key: 'lower', label: '하위(평균 - 2σ)' },
  { key: 'upper', label: '상위(평균 + 2σ)' },
]
const branch = (orientation: string, prefix: string) => ({
  orientation,
  temperature_k: null,
  temperature: '미기재',
  bundles: [
    { day: '2026-10-05', dated: true, speed: null, runs: [run(`${prefix}1`), run(`${prefix}2`)] },
    { day: '2026-10-01', dated: true, speed: null, runs: [run(`${prefix}3`)] },
  ],
})
const DATA: TestData = {
  recommended: 'tests',
  default: { source: 'tensile', branch: 1, bundle: 0 },
  current: null,
  newer: null,
  sources: [
    {
      key: 'flexural',
      label: '굽힘',
      reason: null,
      linear_only: true,
      stats: STATS.slice(0, 1),
      min_runs: 2,
      left_out: 0,
      start: 0,
      branches: [branch('MD', 'f')],
    },
    {
      key: 'tensile',
      label: '인장',
      reason: null,
      linear_only: false,
      stats: STATS,
      min_runs: 1,
      left_out: 1,
      start: 1,
      branches: [branch('TD', 't'), branch('MD', 'm')],
    },
    {
      key: 'shear',
      label: '전단',
      reason: '처리해서 채택한 결과가 없습니다.',
      linear_only: false,
      stats: [],
      min_runs: 1,
      left_out: 2,
      start: 0,
      branches: [],
    },
  ],
}

let data: TestData
let rows: MaterialPurposes[]

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  data = DATA
  rows = ['a', 'b'].map((id) => material(id, 'data', [format('dyna', 'full', null)]))
  get.mockImplementation((path: string) => {
    if (path === '/fitting/purposes') return Promise.resolve([DROP])
    if (path === '/workspaces/options') return Promise.resolve([])
    if (path.startsWith('/fitting/test-data?')) return Promise.resolve(data)
    return Promise.reject(new Error(`모르는 주소 ${path}`))
  })
  post.mockImplementation((path: string, body: Record<string, string[] | string>) => {
    if (path === '/fitting/purpose-readiness')
      return Promise.resolve(
        rows
          .filter((one) => body.material_ids.includes(one.material_id))
          .map((one) => {
            const card = `new-${one.material_id}`
            return body.card_ids.includes(card)
              ? { ...one, chosen: { card_id: card, label: `고른 시험 ${one.material_id}`, lacks: ['푸아송비'] } }
              : one
          })
      )
    if (path === '/fitting/test-data/card')
      return Promise.resolve({ id: `new-${body.material_id as string}` })
    return Promise.reject(new Error(`모르는 주소 ${path}`))
  })
})

function Where() {
  return <output data-testid="where">{useLocation().search}</output>
}
const page = (at: string) =>
  render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route path="/easy/requests/new" element={<EasyRequestNewPage />} />
        <Route path="*" element={<EasyCardsPage />} />
      </Routes>
      <Where />
    </MemoryRouter>
  )
const where = () => new URLSearchParams(screen.getByTestId('where').textContent ?? '')
const asked = () => post.mock.calls.filter(([path]) => path === '/fitting/test-data/card').map((one) => one[1])

const ONE = '/easy/cards?step=data&m=a&purpose=drop'

describe('재료 하나', () => {
  it('인장 · 가장 최근 시험일 · 평균이 기본이고, 만든 카드가 주소에 남는다', async () => {
    page(ONE)
    fireEvent.click(await screen.findByRole('button', { name: '다음' }))
    await screen.findByText('어느 솔버로 푸나요?')
    expect(asked()).toEqual([
      {
        material_id: 'a',
        purpose: 'drop',
        test_type_key: 'tensile',
        orientation: 'MD',
        temperature_k: null,
        test_run_ids: ['m1', 'm2'],
        stat: 'mean',
      },
    ])
    expect(where().get('cards')).toBe('new-a')
    expect(where().get('step')).toBe('solver')
  })

  it('다른 시험을 더하고 하위로 만든다', async () => {
    page(ONE)
    fireEvent.click(await screen.findByLabelText('시험 m3'))
    fireEvent.click(screen.getByRole('button', { name: /하위/ }))
    fireEvent.click(screen.getByRole('button', { name: '다음' }))
    await screen.findByText('어느 솔버로 푸나요?')
    expect(asked()[0]).toMatchObject({ test_run_ids: ['m1', 'm2', 'm3'], stat: 'lower' })
  })

  it('한 건만 남으면 하위를 풀고 평균으로 돌아간다', async () => {
    page(ONE)
    fireEvent.click(await screen.findByRole('button', { name: /하위/ }))
    fireEvent.click(screen.getByLabelText('시험 m1'))
    expect(screen.getByText(/2건 이상이어야/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '다음' }))
    await screen.findByText('어느 솔버로 푸나요?')
    expect(asked()[0]).toMatchObject({ test_run_ids: ['m2'], stat: 'mean' })
  })

  it('원천을 바꾸면 그 원천의 최신 묶음이 서고, 못 만드는 원천은 까닭을 말한다', async () => {
    page(ONE)
    const bend = await screen.findByRole('button', { name: '굽힘' })
    expect(screen.queryByText(/선형 탄성 전용/)).toBeNull()
    fireEvent.click(bend)
    expect(screen.getByText(/평균으로만/)).toBeInTheDocument()
    // 소성이 없다는 것은 카드를 만들기 전에 말한다.
    expect(screen.getByText(/선형 탄성 전용/)).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('시험 f1'))
    expect(screen.getByRole('button', { name: '다음' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '전단' }))
    expect(screen.getByText('처리해서 채택한 결과가 없습니다.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '다음' })).toBeDisabled()
  })

  it('확정 카드가 있으면 그것이 기본이고, 새 시험이 있으면 알린다', async () => {
    data = {
      ...DATA,
      recommended: 'card',
      current: { code: 'C-1', label: '확정 카드', status: 'published' },
      newer: { card_code: 'C-1', card_day: '2026-10-01', day: '2026-10-05', count: 2 },
    }
    page(ONE)
    expect(await screen.findByText(/새 시험.*2026-10-05/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '다음' }))
    await screen.findByText('어느 솔버로 푸나요?')
    expect(asked()).toEqual([])
    expect(where().get('cards')).toBeNull()
  })

  it('고른 카드를 못 쓰게 됐으면 말한다', async () => {
    page('/easy/cards?step=solver&m=a&purpose=drop&cards=gone')
    expect(await screen.findByText(/카드 1개를 쓸 수 없어/)).toBeInTheDocument()
  })

  it('고른 시험으로 솔버 카드가 안 나오면 빈 칸을 말한다', async () => {
    page('/easy/cards?step=card&m=a&purpose=drop&solver=dyna&cards=new-a')
    expect(await screen.findByText(/푸아송비 값이 없습니다/)).toBeInTheDocument()
  })
})

/** 인장이 한 갈래(최신 묶음 먼저)뿐인 재료. */
const only = (...bundles: ReturnType<typeof run>[][]): TestData => ({
  ...DATA,
  default: { source: 'tensile', branch: 0, bundle: 0 },
  sources: [
    {
      ...DATA.sources[1],
      start: 0,
      branches: [
        {
          ...branch('MD', 'x'),
          bundles: bundles.map((runs, at) => ({
            day: `2026-10-0${9 - at}`,
            dated: true,
            speed: null,
            runs,
          })),
        },
      ],
    },
  ],
})
const refuse = (reasons: string[]) =>
  Promise.reject(
    new ApiError(422, {
      error: { code: 'MNX-FITTING-0058', message: '볼 것이 있습니다.', details: { reasons } },
    } as ConstructorParameters<typeof ApiError>[1])
  )

describe('채택 전 시험', () => {
  it('채택한 것이 없으면 그것으로 만들고, 그렇다고 말한다', async () => {
    data = only([run('p1', false), run('p2', false)])
    page(ONE)
    expect(await screen.findByText(/채택 전 시험 2건은 기본 처리로/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '다음' }))
    await screen.findByText('어느 솔버로 푸나요?')
    expect(asked()[0]).toMatchObject({ test_run_ids: ['p1', 'p2'] })
  })

  it('같은 묶음에 채택한 것이 있으면 그것만 골라져 있다', async () => {
    data = only([run('p1', false), run('m1')])
    page(ONE)
    fireEvent.click(await screen.findByRole('button', { name: '다음' }))
    await screen.findByText('어느 솔버로 푸나요?')
    expect(asked()[0]).toMatchObject({ test_run_ids: ['m1'] })
  })

  it('원천을 바꿔도 채택한 시험이 있는 묶음이 먼저 선다', async () => {
    const mixed = only([run('p1', false)], [run('m1')])
    data = { ...DATA, sources: [DATA.sources[0], mixed.sources[0]], default: { source: 'flexural', branch: 0, bundle: 0 } }
    page(ONE)
    fireEvent.click(await screen.findByRole('button', { name: '인장' }))
    expect(screen.getByLabelText('시험 m1')).toBeChecked()
    expect(screen.getByLabelText(/시험 p1/)).not.toBeChecked()
  })

  it('담당자가 볼 것이 나오면 까닭을 보이고, 그대로 요청서에 적힌다', async () => {
    data = only([run('p1', false)])
    const long = `시험 p1 — 인장강도: **내려갔다가** ${'가'.repeat(200)} 끝말`
    const usual = post.getMockImplementation()!
    post.mockImplementation((path: string, body: never) =>
      path === '/fitting/test-data/card' ? refuse([long]) : usual(path, body)
    )
    page(ONE)
    fireEvent.click(await screen.findByRole('button', { name: '다음' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('인장강도: 내려갔다가')
    expect(where().get('step')).toBe('data')
    fireEvent.click(screen.getByRole('link', { name: '이 내용으로 요청하기' }))
    const memo = await screen.findByLabelText<HTMLTextAreaElement>(/추가로 알릴 것/)
    expect(memo.value).toContain('끝말')
    expect(where().get('m')).toBe('a')
    expect(where().get('purpose')).toBe('drop')
  })
})

describe('여러 재료', () => {
  it('카드 없는 재료를 한 번에 만들고, 못 만든 재료는 이름을 댄다', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/fitting/purposes') return Promise.resolve([DROP])
      if (path.includes('material_id=b'))
        return Promise.resolve({ ...DATA, recommended: 'card', default: null, sources: [] })
      return Promise.resolve(DATA)
    })
    page('/easy/cards?step=data&m=a,b&purpose=drop')
    fireEvent.click(await screen.findByRole('button', { name: /카드 없는 2종/ }))
    expect(await screen.findByText(/재료 b — 카드로 만들 시험이 없습니다/)).toBeInTheDocument()
    expect(await screen.findByText('고른 시험 a')).toBeInTheDocument()
    expect(where().get('cards')).toBe('new-a')
    expect(screen.getByRole('link', { name: '못 만든 1종 요청하기' })).toHaveAttribute(
      'href',
      '/easy/requests/new?m=b&purpose=drop'
    )
  })

  it('한 재료를 바꿔도 다른 재료의 선택은 남는다', async () => {
    page('/easy/cards?step=data&m=a,b&purpose=drop&cards=new-a')
    await screen.findByText('고른 시험 a')
    fireEvent.click(screen.getByRole('button', { name: '재료 b 시험데이터 고르기' }))
    fireEvent.click(await screen.findByRole('button', { name: '적용' }))
    await waitFor(() => expect(where().get('cards')).toBe('new-a,new-b'))
  })
})
