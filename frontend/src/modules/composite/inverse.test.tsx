/** 「역공학 처리」 단추와 진행 상태 화면 — 물을 것만 묻는지, 끝난 까닭과 비교가 서는지. */

import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { InverseButton, InverseProgress, useInverseAction } from '@/modules/composite/InverseAction'
import InverseRunPage from '@/modules/composite/InverseRunPage'
import InverseRunsPage from '@/modules/composite/InverseRunsPage'
import { POLL_MS } from '@/modules/composite/api'

const readiness = vi.fn()
const start = vi.fn()
const runs = vi.fn()
const run = vi.fn()
const cancel = vi.fn()
vi.mock('@/modules/composite/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/modules/composite/api')>()),
  compositeApi: {
    readiness: (...args: unknown[]) => readiness(...args),
    start: (...args: unknown[]) => start(...args),
    runs: (...args: unknown[]) => runs(...args),
    run: (...args: unknown[]) => run(...args),
    cancel: (...args: unknown[]) => cancel(...args),
  },
}))

const input = (key: string, label: string, value: number | null, kept_in = 'test') => ({
  key,
  label,
  value,
  si_unit: 'm',
  dimension: 'length',
  source: value === null ? null : '시편 실측',
  kept_in,
})

const READY = {
  applies: true,
  problem: null,
  inputs: [
    input('width', '시편 폭', 0.01),
    input('support_radius', '받침 롤러 반지름', 0.002),
    input('nose_radius', '누름 롤러 반지름', 0.002),
  ],
  laws: [
    { key: 'swift', label: 'Swift', evaluations: 40 },
    { key: 'hs', label: 'Hockett-Sherby', evaluations: 50 },
  ],
  suggested_laws: ['swift'],
  law_reasons: ['기울기가 끝까지 줄지 않는다.'],
  simulated_solver: false,
  active_run_id: null,
  last_run_id: null,
}

const RUN = {
  id: 'inv-1',
  status: 'running',
  test_run_id: 't-1',
  test_name: '굽힘 01',
  test_code: 'T-1',
  material_id: 'm-1',
  material_name: '가상 재료',
  geometry_source: 'specimen',
  procedure: 'bending.3point@1',
  laws: ['swift'],
  law_source: 'expert',
  law_reasons: ['기울기가 끝까지 줄지 않는다.'],
  solver: 'lsdyna',
  jobs_done: 17,
  jobs_total: 40,
  cancel_requested: false,
  message: null,
  result_id: null,
  created_by: '시험자',
  created_at: '2026-12-31T01:00:00Z',
  started_at: null,
  finished_at: null,
  inputs: READY.inputs,
  engine_version: '0.5.0',
  engine_commit: 'eb07723aaaa',
  trials: [],
  can_cancel: true,
}

const TRIAL = {
  law: 'swift',
  status: 'blocked',
  message: '최대 하중 오차가 기준을 넘었습니다.',
  jobs_done: 40,
  coefficients: [
    { key: 'swift_k', label: 'K', value: 500e6, si_unit: 'Pa', dimension: 'stress' },
  ],
  metrics: [
    { name: 'max_load', observed: 10, simulated: 13, si_unit: 'N', error_pct: 30 },
  ],
  r2: 0.9,
  tested_strain: 0.03,
  measured: { x: [0, 0.001], y: [0, 10] },
  simulated: { x: [0, 0.001], y: [0, 13] },
  hardening: { x: [0, 0.5], y: [1e8, 4e8] },
}

beforeEach(() => {
  for (const one of [readiness, start, runs, run, cancel]) one.mockReset()
  readiness.mockResolvedValue(READY)
  start.mockResolvedValue(RUN)
  run.mockResolvedValue(RUN)
})

const registered = vi.fn()

function Panel({ enabled = true }: { enabled?: boolean }) {
  const action = useInverseAction('t-1', enabled, registered)
  return (
    <MemoryRouter>
      <InverseButton action={action} />
      <InverseProgress action={action} />
    </MemoryRouter>
  )
}

const button = () => screen.findByRole('button', { name: '역공학 처리' })

describe('역공학 처리 단추', () => {
  it('다 있으면 한 번 눌러 바로 시작하고 진행이 보인다', async () => {
    render(<Panel />)
    await userEvent.click(await button())
    expect(await screen.findByText('해석 17 / 40')).toBeInTheDocument()
    expect(start).toHaveBeenCalledWith({ test_run_id: 't-1', law: null, inputs: {} })
    expect(screen.getByRole('button', { name: '역공학 처리 중' })).toBeDisabled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('없는 값만 묻고 화면 단위를 SI 로 바꿔 보낸다', async () => {
    readiness.mockResolvedValue({
      ...READY,
      inputs: [READY.inputs[0], input('support_radius', '받침 롤러 반지름', null)],
    })
    render(<Panel />)
    await userEvent.click(await button())
    const field = await screen.findByLabelText('받침 롤러 반지름 (mm)')
    expect(screen.queryByLabelText(/시편 폭/)).not.toBeInTheDocument()
    expect(screen.getByText('기울기가 끝까지 줄지 않는다.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '시작' })).toBeDisabled()

    await userEvent.type(field, '2mm')
    expect(screen.getByRole('alert')).toHaveTextContent('0보다 큰 숫자')
    await userEvent.clear(field)
    await userEvent.type(field, '2')
    await userEvent.selectOptions(screen.getByLabelText('경화식'), 'hs')
    await userEvent.click(screen.getByRole('button', { name: '시작' }))
    await waitFor(() => expect(start).toHaveBeenCalled())
    const sent = start.mock.calls[0][0]
    expect(sent.law).toBe('hs')
    expect(sent.inputs.support_radius).toBeCloseTo(0.002, 9)
  })

  it('못 돌리는 까닭을 말하고 시작 단추를 안 보인다', async () => {
    readiness.mockResolvedValue({ ...READY, problem: '해석 프로그램이 연결되어 있지 않습니다.' })
    render(<Panel />)
    await userEvent.click(await button())
    expect(await screen.findByText('해석 프로그램이 연결되어 있지 않습니다.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '시작' })).not.toBeInTheDocument()
  })

  it('이미 돌린 시험은 바로 시작하지 않고 창을 연다', async () => {
    readiness.mockResolvedValue({ ...READY, last_run_id: 'inv-1' })
    run.mockResolvedValue({ ...RUN, status: 'blocked', message: '기준을 넘었습니다.', can_cancel: false })
    render(<Panel />)
    expect(await screen.findByText('기준을 넘었습니다.')).toBeInTheDocument()
    await userEvent.click(await button())
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(start).not.toHaveBeenCalled()
  })

  it('끝나면 결과 탭을 다시 읽게 한다', async () => {
    readiness.mockResolvedValue({ ...READY, last_run_id: 'inv-1' })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      render(<Panel />)
      expect(await screen.findByText('해석 17 / 40')).toBeInTheDocument()
      run.mockResolvedValue({ ...RUN, status: 'done', can_cancel: false })
      await act(() => vi.advanceTimersByTimeAsync(POLL_MS + 10))
      expect(await screen.findByText(/탄소성 곡선을 등록했습니다/)).toBeInTheDocument()
      expect(registered).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('굽힘이 아니면 묻지도 않는다', async () => {
    render(<Panel enabled={false} />)
    await act(async () => {})
    expect(readiness).not.toHaveBeenCalled()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})

describe('진행 상태 화면', () => {
  it('목록에 상태와 해석 횟수가 선다', async () => {
    runs.mockResolvedValue({ items: [RUN], total: 1, limit: 50, offset: 0 })
    render(
      <MemoryRouter>
        <InverseRunsPage />
      </MemoryRouter>
    )
    expect(await screen.findByText('가상 재료')).toBeInTheDocument()
    expect(screen.getByText('해석 중')).toBeInTheDocument()
    expect(screen.getByText('17 / 40')).toBeInTheDocument()
  })

  it('기준 밖이어도 비교와 오차를 보인다', async () => {
    run.mockResolvedValue({ ...RUN, status: 'blocked', can_cancel: false, trials: [TRIAL] })
    render(
      <MemoryRouter initialEntries={['/composite/inverse/inv-1']}>
        <Routes>
          <Route path="/composite/inverse/:runId" element={<InverseRunPage />} />
        </Routes>
      </MemoryRouter>
    )
    expect(await screen.findByText('30.0 %')).toBeInTheDocument()
    expect(screen.getByText('하중-처짐 비교')).toBeInTheDocument()
    expect(screen.getByText('500 MPa')).toBeInTheDocument()
    expect(screen.getByText('기준 밖')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '굽힘 01' })).toHaveAttribute('href', '/test-runs/t-1')
  })
})
