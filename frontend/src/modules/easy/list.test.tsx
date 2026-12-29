/** 재료 찾기의 목록 — 트리 · 하위 분류로 들어가기, 이어 받기, 돌아왔을 때 보던 데까지 그대로인지. */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useNavigate } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import EasyCardsPage from '@/modules/easy/EasyCardsPage'
import { DROP } from '@/modules/easy/fixtures'
import { forgetLists } from '@/modules/easy/materialList'

const get = vi.fn()
const post = vi.fn()

vi.mock('@/shared/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/client')>()),
  api: { get: (path: string) => get(path), post: (path: string, body: unknown) => post(path, body) },
}))

const material = (i: number, family: string, category: string) => ({
  id: `${category}-${i}`,
  record_name: `${category} ${i}`,
  code: `M-${i}`,
  family,
  category,
})
const MATERIALS = [
  ...Array.from({ length: 120 }, (_, i) => material(i, '금속', '냉연')),
  ...Array.from({ length: 3 }, (_, i) => material(i, '금속', '열연')),
  ...Array.from({ length: 2 }, (_, i) => material(i, '고분자', 'PC')),
]
const leaf = (one: (typeof MATERIALS)[number]) => ({
  id: one.id,
  name: one.record_name,
  family: one.family,
  category: one.category,
})
const TREE = {
  truncated: false,
  products: [
    {
      product: '폰 A',
      parts: [
        { part: '커버', part_codes: ['SA-1'], materials: [leaf(MATERIALS[0]), leaf(MATERIALS[123])] },
        { part: '브래킷', part_codes: [], materials: [leaf(MATERIALS[0])] },
      ],
    },
  ],
}
let failing = false

beforeEach(() => {
  vi.clearAllMocks()
  failing = false
  forgetLists()
  get.mockImplementation((path: string) => {
    const url = new URL(path, 'http://x')
    const at = (key: string) => url.searchParams.get(key)
    if (path === '/fitting/purposes?addons=true') return Promise.resolve([DROP])
    if (path === '/materials/parts/tree') return Promise.resolve(TREE)
    if (path === '/materials/classifications')
      return Promise.resolve([
        { family: '고분자', category: 'PC', count: 2 },
        { family: '금속', category: '냉연', count: 120 },
        { family: '금속', category: '열연', count: 3 },
      ])
    if (url.pathname === '/materials') {
      if (failing) return Promise.reject(new Error('끊김'))
      const found = MATERIALS.filter(
        (one) =>
          (!at('family') || one.family === at('family')) &&
          (!at('category') || one.category === at('category')) &&
          (!at('q') || one.record_name.includes(at('q')!))
      )
      const offset = Number(at('offset') ?? 0)
      return Promise.resolve({
        items: found.slice(offset, offset + Number(at('limit'))),
        total: found.length,
      })
    }
    return Promise.reject(new Error(`모르는 주소 ${path}`))
  })
  post.mockImplementation((_path: string, body: { material_ids: string[] }) =>
    Promise.resolve(
      body.material_ids.map((id) => ({ material_id: id, material_name: id, chosen: null, purposes: [] }))
    )
  )
})

let navigate: ReturnType<typeof useNavigate>
function Page() {
  navigate = useNavigate()
  return <EasyCardsPage />
}
const open = (at = '/easy/cards') =>
  render(
    <MemoryRouter initialEntries={[at]}>
      <main>
        <Page />
      </main>
    </MemoryRouter>
  )
const rows = () => screen.getAllByRole('row').length - 1
const inner = async (name: RegExp) =>
  within(await screen.findByRole('group', { name: '하위 분류' })).findByRole('button', { name })

describe('재료 목록', () => {
  it('트리에서 고르면 그 항목의 재료와 전체 수가 나오고, 이어 받으면 끝까지 간다', async () => {
    open()
    expect(await screen.findByText('전체 125종')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: '금속 펼치기' }))
    fireEvent.click(await screen.findByText('냉연', { selector: 'li li span' }))
    expect(await screen.findByText('전체 120종')).toBeInTheDocument()
    expect(rows()).toBe(50)
    fireEvent.click(screen.getByRole('button', { name: '더 보기' }))
    expect(await screen.findByText('100 / 120종')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '더 보기' }))
    await waitFor(() => expect(rows()).toBe(120))
    expect(screen.queryByRole('button', { name: '더 보기' })).not.toBeInTheDocument()
    expect(screen.queryByText('PC 0')).not.toBeInTheDocument()
  })

  it('하위 분류로 한 단계씩 들어가고 한 번에 나온다', async () => {
    open()
    fireEvent.click(await inner(/금속\s*123/))
    expect(await screen.findByText('전체 123종')).toBeInTheDocument()
    fireEvent.click(await inner(/열연\s*3/))
    expect(await screen.findByText('전체 3종')).toBeInTheDocument()
    // 트리도 따라와 있다.
    expect(screen.getByText('열연', { selector: 'li li span' }).closest('button')).toHaveAttribute(
      'aria-current',
      'true'
    )
    fireEvent.click(screen.getByRole('button', { name: '전체' }))
    expect(await screen.findByText('전체 125종')).toBeInTheDocument()
    expect(screen.getByText('최근 등록 재료')).toBeInTheDocument()
  })

  it('재료를 고르고 돌아오면 보던 데까지 그대로, 새로 들어가면 처음부터', async () => {
    open('/easy/cards?at=class&at=금속&at=냉연')
    fireEvent.click(await screen.findByRole('button', { name: '더 보기' }))
    await waitFor(() => expect(rows()).toBe(100))
    const main = screen.getByRole('main')
    main.scrollTop = 700
    fireEvent.scroll(main)
    fireEvent.click(screen.getByRole('button', { name: '냉연 80' }))
    await waitFor(() => expect(screen.queryByText('냉연 80', { selector: 'td *' })).not.toBeInTheDocument())
    main.scrollTop = 0
    act(() => navigate(-1))
    await waitFor(() => expect(rows()).toBe(100))
    expect(main.scrollTop).toBe(700)
    fireEvent.click(screen.getByRole('button', { name: '금속' }))
    expect(await screen.findByText('전체 123종')).toBeInTheDocument()
    fireEvent.click(await inner(/냉연/))
    expect(await screen.findByText('전체 120종')).toBeInTheDocument()
    expect(rows()).toBe(50)
  })

  it('제품은 부품이 겹쳐도 한 번만 세고, 부품코드 검색은 까닭을 적는다', async () => {
    open('/easy/cards?at=product&at=폰 A')
    expect(await screen.findByText('전체 2종')).toBeInTheDocument()
    expect(await inner(/커버 · SA-1\s*2/)).toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'SA-1' } })
    expect(await screen.findByText('「SA-1」 검색 결과')).toBeInTheDocument()
    expect(await screen.findAllByText('폰 A · 커버 · SA-1')).toHaveLength(2)
  })

  it('이어 받다 끊기면 받은 것은 두고 다시 시도한다', async () => {
    open('/easy/cards?at=class&at=금속&at=냉연')
    const more = await screen.findByRole('button', { name: '더 보기' })
    failing = true
    fireEvent.click(more)
    const again = await screen.findByRole('button', { name: '다시 시도' })
    expect(rows()).toBe(50)
    failing = false
    fireEvent.click(again)
    await waitFor(() => expect(rows()).toBe(100))
  })

  it('여러 개 — 안 펼친 분류도 통째로 담는다', async () => {
    open('/easy/cards?multi=1&at=class&at=금속')
    fireEvent.click(await screen.findByRole('checkbox', { name: '열연 전체' }))
    expect(await screen.findByText('재료 3종 담음')).toBeInTheDocument()
  })
})
