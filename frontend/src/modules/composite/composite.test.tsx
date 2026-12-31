/** 역공학 실행 · 추정 물성 — 고르기 전에 막는지, 추정값이라는 표시와 유효 범위가 서는지. */

import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import EstimatedDetailPage from '@/modules/composite/EstimatedDetailPage'
import EstimatedPage from '@/modules/composite/EstimatedPage'
import InversePage from '@/modules/composite/InversePage'
import InverseRunPage from '@/modules/composite/InverseRunPage'

const procedures = vi.fn()
const history = vi.fn()
const one = vi.fn()
vi.mock('@/modules/composite/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/modules/composite/api')>()),
  compositeApi: {
    procedures: () => procedures(),
    runs: (...args: unknown[]) => history(...args),
    run: (...args: unknown[]) => one(...args),
  },
}))

const create = vi.fn()
const updateNote = vi.fn()
const remove = vi.fn()
vi.mock('@/modules/materials/api.groups', () => ({
  groupsApi: {
    create: (...args: unknown[]) => create(...args),
    updateNote: (...args: unknown[]) => updateNote(...args),
    remove: (...args: unknown[]) => remove(...args),
  },
}))

const materials = vi.fn()
vi.mock('@/modules/materials/api', () => ({
  materialsApi: { list: (...args: unknown[]) => materials(...args) },
}))

const tests = vi.fn()
vi.mock('@/modules/tests/api', () => ({
  testsApi: { runs: (...args: unknown[]) => tests(...args) },
}))

const createCardFromGroup = vi.fn()
vi.mock('@/modules/fitting/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/modules/fitting/api')>()),
  fittingApi: {
    createCardFromGroup: (...args: unknown[]) => createCardFromGroup(...args),
    inherited: () => Promise.resolve([]),
  },
}))

const VERIFICATION = '실제 시험 데이터로는 확인 전.'
const PROCEDURE = {
  id: 'bending.3point.plastic',
  label: '3점 굽힘 탄소성',
  applies_to: ['flexural'],
  version: '1',
  verification: VERIFICATION,
  min_members: 1,
  makes_values: [],
  params: [
    {
      name: 'deflection_by',
      label: '처짐 측정',
      type: 'choice',
      required: true,
      default: null,
      choices: ['gauge', 'crosshead'],
      choice_labels: { gauge: '처짐계', crosshead: '크로스헤드' },
    },
    { name: 'youngs_modulus_gpa', label: '탄성계수 E (GPa)', type: 'float', default: null },
  ],
}
const ROW = {
  id: 'run-1',
  material_id: 'mat-1',
  material_name: 'M-1 가상강',
  procedure: 'bending.3point.plastic@1',
  label: '3점 굽힘 탄소성',
  verification: VERIFICATION,
  test_count: 1,
  layers: [
    {
      position: 1,
      material_id: 'mat-1',
      material_name: 'M-1 가상강',
      thickness: 0.0015,
      estimated: true,
    },
  ],
  fixed: [{ label: '처짐 측정', text: '처짐계', source: '실행할 때 입력' }],
  values: {
    youngs_modulus_fit: 200e9,
    yield_stress_fit: 333e6,
    plastic_strain_max: 0.12,
    force_rmse: 0.0123,
  },
  warning_count: 1,
  cards: [],
  note: null,
  created_by_name: '시험자',
  created_at: '2026-12-31T01:00:00Z',
}
const DETAIL = {
  ...ROW,
  plugin_id: PROCEDURE.id,
  options: {},
  members: [],
  makes_card: true,
  makes_values: [{ key: 'youngs_modulus_fit', label: '탄성계수 E', si_unit: 'Pa' }],
  warnings: ['표 끝은 식이 답한 값입니다.'],
  access: { can_edit: true },
  detail: {
    rows: [
      { plastic_strain: 0, true_stress: 304e6 },
      { plastic_strain: 0.12, true_stress: 520e6 },
      { plastic_strain: 1, true_stress: 700e6 },
    ],
    members: [
      {
        label: 'S-01',
        rmse: 0.0123,
        plastic_strain_max: 0.12,
        machine_compliance: 0,
        deflection: [0.0001, 0.001, 0.002],
        force: [50, 300, 380],
        force_fitted: [49, 302, 379],
      },
    ],
  },
}

/** 느린 서버 흉내 — 틀이 먼저 선 화면을 보고 통과하지 않게. */
function later<T>(value: T): Promise<T> {
  return new Promise((done) => setTimeout(() => done(value), 20))
}

function show(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/composite/inverse" element={<InversePage />} />
        <Route path="/composite/inverse/:runId" element={<InverseRunPage />} />
        <Route path="/composite/estimated" element={<EstimatedPage />} />
        <Route path="/composite/estimated/:runId" element={<EstimatedDetailPage />} />
      </Routes>
    </MemoryRouter>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  procedures.mockImplementation(() => later([PROCEDURE]))
  history.mockImplementation(() => later({ items: [ROW], total: 1, limit: 20, offset: 0 }))
  one.mockImplementation(() => later(DETAIL))
  materials.mockImplementation(() =>
    later({
      items: [{ id: 'mat-1', record_name: 'M-1 가상강', family: '금속', grade: 'G', sample_count: 1 }],
      total: 1,
    })
  )
  tests.mockImplementation(() =>
    later({
      items: [
        { id: 't-1', record_name: '굽힘-1', test_type_key: 'flexural', adopted_result_id: 'r-1' },
        { id: 't-2', record_name: '굽힘-2', test_type_key: 'flexural', adopted_result_id: null },
        { id: 't-3', record_name: '인장-1', test_type_key: 'tensile', adopted_result_id: 'r-3' },
      ],
      total: 3,
    })
  )
  create.mockImplementation(() => later({ id: 'run-1' }))
})

async function pickMaterial() {
  await screen.findByRole('option', { name: '3점 굽힘 탄소성' })
  await userEvent.type(screen.getByLabelText('재료'), '가상{Enter}')
  await userEvent.click(await screen.findByRole('button', { name: /M-1 가상강/ }))
  await screen.findByRole('table', { name: '쓸 시험' })
}

describe('역공학 실행', () => {
  it('절차가 받는 종류의 채택된 시험만 고르게 한다', async () => {
    show('/composite/inverse')
    await pickMaterial()
    const table = within(screen.getByRole('table', { name: '쓸 시험' }))
    expect(table.getByText('굽힘-1')).toBeInTheDocument()
    expect(table.queryByText('굽힘-2')).toBeNull()
    expect(table.queryByText('인장-1')).toBeNull()
    expect(screen.getByText(/채택된 처리 결과가 없는 1건은 뺐습니다/)).toBeInTheDocument()
  })

  it('시험과 필수 칸을 고르기 전에는 실행을 막고, 고르면 그대로 보낸다', async () => {
    show('/composite/inverse')
    await pickMaterial()
    expect(screen.getByRole('button', { name: /실행$/ })).toBeDisabled()
    await userEvent.click(screen.getByLabelText('굽힘-1 선택'))
    expect(screen.getByRole('button', { name: '시험 1건으로 실행' })).toBeDisabled()
    await userEvent.selectOptions(screen.getByLabelText(/처짐 측정/), 'crosshead')
    await userEvent.type(screen.getByLabelText(/탄성계수 E/), '200')
    await userEvent.click(screen.getByRole('button', { name: '시험 1건으로 실행' }))
    await screen.findByRole('heading', { name: /하중-처짐 비교/ })
    expect(create).toHaveBeenCalledWith({
      plugin_id: 'bending.3point.plastic',
      run_ids: ['t-1'],
      options: { deflection_by: 'crosshead', youngs_modulus_gpa: '200' },
    })
  })

  it('서버가 거절한 까닭을 그대로 보인다', async () => {
    create.mockImplementation(() => Promise.reject(new Error('거의 탄성인 시험입니다.')))
    show('/composite/inverse')
    await pickMaterial()
    await userEvent.click(screen.getByLabelText('굽힘-1 선택'))
    await userEvent.selectOptions(screen.getByLabelText(/처짐 측정/), 'gauge')
    await userEvent.click(screen.getByRole('button', { name: '시험 1건으로 실행' }))
    expect(await screen.findByText('거의 탄성인 시험입니다.')).toBeInTheDocument()
  })

  it('지난 실행에 「검증 전」 과 하중 오차를 적는다', async () => {
    show('/composite/inverse')
    const table = within(await screen.findByRole('table', { name: '지난 실행' }))
    expect(table.getByText('검증 전')).toBeInTheDocument()
    expect(table.getByText('1.23 %')).toBeInTheDocument()
  })
})

describe('역공학 실행 하나', () => {
  it('시편마다 비교 곡선과 경고를 보이고, 지운 뒤 목록으로 간다', async () => {
    remove.mockImplementation(() => later(undefined))
    show('/composite/inverse/run-1')
    expect(await screen.findByText('S-01')).toBeInTheDocument()
    expect(screen.getByText('표 끝은 식이 답한 값입니다.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '삭제' }))
    const dialog = within(await screen.findByRole('dialog'))
    await userEvent.click(dialog.getByRole('button', { name: '삭제' }))
    await screen.findByRole('table', { name: '지난 실행' })
    expect(remove).toHaveBeenCalledWith('run-1')
  })

  it('고칠 권한이 없으면 삭제 단추가 없다', async () => {
    one.mockImplementation(() => later({ ...DETAIL, access: { can_edit: false } }))
    show('/composite/inverse/run-1')
    await screen.findByText('S-01')
    expect(screen.queryByRole('button', { name: '삭제' })).toBeNull()
  })
})

describe('추정 물성', () => {
  it('값 옆에 유효 범위와 고정한 값을 함께 적는다', async () => {
    show('/composite/estimated')
    const table = within(await screen.findByRole('table', { name: '추정 물성' }))
    expect(table.getByText('200 GPa')).toBeInTheDocument()
    expect(table.getByText('0 ~ 0.12')).toBeInTheDocument()
    expect(table.getByText('처짐 측정 처짐계')).toBeInTheDocument()
    expect(table.getByText('검증 전')).toBeInTheDocument()
  })

  it('시험이 이른 구간과 식으로 늘린 구간을 가른다', async () => {
    show('/composite/estimated/run-1')
    const table = within(await screen.findByRole('table', { name: '소성 표' }))
    expect(table.getAllByText('시험 구간')).toHaveLength(2)
    expect(table.getAllByText('식으로 늘림')).toHaveLength(1)
  })

  it('카드는 이 실행의 결과로 만든다', async () => {
    createCardFromGroup.mockImplementation(() => later({ id: 'card-1' }))
    show('/composite/estimated/run-1')
    await userEvent.click(await screen.findByRole('button', { name: '카드 만들기' }))
    const dialog = within(await screen.findByRole('dialog'))
    await userEvent.click(dialog.getByRole('button', { name: '생성' }))
    await waitFor(() =>
      expect(createCardFromGroup).toHaveBeenCalledWith(
        expect.objectContaining({ group_result_id: 'run-1', label: '3점 굽힘 탄소성 추정' })
      )
    )
  })
})
