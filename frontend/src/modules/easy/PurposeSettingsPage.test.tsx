/** 사용목적 · 카드 분류 — 등록했는데 분류 안 한 형식을 앞에 세우고, 고른 분류가 그대로 가는지. */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import PurposeSettingsPage from '@/modules/easy/PurposeSettingsPage'
import type { PurposeSettings } from '@/modules/easy/purposeSettings'

const get = vi.fn()
const put = vi.fn()
const post = vi.fn()
const user = { is_system_admin: false, is_data_manager: true, memberships: [] }

vi.mock('@/shared/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/client')>()),
  api: {
    get: (path: string) => get(path),
    put: (path: string, body: unknown) => put(path, body),
    post: (path: string, body: unknown) => post(path, body),
  },
}))
vi.mock('@/shared/auth/AuthContext', () => ({ useAuth: () => ({ user }) }))

const purpose = (key: string, label: string) => ({
  key,
  label,
  hint: '',
  models: '',
  basic_note: '',
  plastic: true,
  addon: false,
  hidden: false,
  builtin: true,
  changed: false,
  empty: false,
})
const XIA = {
  key: 'deck_xia',
  label: '박스 Xia',
  builtin: false,
  requires: ['초기 항복'],
  solver: 'LS-DYNA',
  levels: {},
  changed: false,
}
const SETTINGS: PurposeSettings = {
  purposes: [purpose('static', '구조 강도'), purpose('drop', '낙하 · 충격')],
  formats: [
    { ...XIA, key: 'optical', label: '광학', builtin: true, solver: '' },
    { ...XIA, key: 'dyna', label: 'MAT_024', builtin: true, levels: { static: 'full', drop: 'basic' } },
    XIA,
  ],
  solvers: ['Abaqus', 'LS-DYNA'],
}

beforeEach(() => {
  vi.clearAllMocks()
  user.is_data_manager = true
  get.mockResolvedValue(SETTINGS)
})

describe('사용목적 · 카드 분류', () => {
  it('등록한 형식을 구조와 낙하에 넣는다', async () => {
    put.mockResolvedValue({
      ...SETTINGS,
      formats: [{ ...XIA, levels: { static: 'full', drop: 'full' }, changed: true }],
    })
    render(<PurposeSettingsPage />)
    fireEvent.click(await screen.findByRole('button', { name: '박스 Xia 분류하기' }))
    for (const name of ['구조 강도', '낙하 · 충격'])
      fireEvent.click(
        within(screen.getByRole('group', { name })).getByRole('button', { name: '맞는 카드' })
      )
    fireEvent.click(screen.getByRole('button', { name: '저장' }))
    await waitFor(() => expect(screen.queryByText(/분류를 기다리는 형식/)).toBeNull())
    expect(put).toHaveBeenCalledWith('/fitting/purpose-settings/formats/deck_xia', {
      solver: 'LS-DYNA',
      levels: { static: 'full', drop: 'full' },
    })
    expect(screen.getAllByText('맞음')).toHaveLength(2)
  })

  it('짐작한 솔버가 있어도 정의에 있는 솔버를 전부 고를 수 있고, 없으면 적는다', async () => {
    get.mockResolvedValue({ ...SETTINGS, solvers: ['CST Studio Suite', 'HFSS', 'LS-DYNA'] })
    put.mockResolvedValue(SETTINGS)
    render(<PurposeSettingsPage />)
    fireEvent.click(await screen.findByRole('button', { name: '박스 Xia 분류하기' }))
    const picker = screen.getByLabelText('솔버')
    expect(picker).toHaveValue('LS-DYNA')
    expect(within(picker).getByRole('option', { name: 'CST Studio Suite' })).toBeInTheDocument()
    fireEvent.change(picker, { target: { value: 'HFSS' } })
    fireEvent.click(screen.getByRole('button', { name: '저장' }))
    await waitFor(() => expect(put).toHaveBeenCalledTimes(1))
    expect(put.mock.calls[0][1].solver).toBe('HFSS')

    fireEvent.click(await screen.findByRole('button', { name: '박스 Xia 분류하기' }))
    const again = screen.getByLabelText('솔버')
    const direct = within(again).getByRole<HTMLOptionElement>('option', { name: /직접 입력/ })
    fireEvent.change(again, { target: { value: direct.value } })
    expect(screen.getByRole('button', { name: '저장' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('새 솔버 이름'), { target: { value: 'Feko' } })
    fireEvent.click(screen.getByRole('button', { name: '저장' }))
    await waitFor(() => expect(put).toHaveBeenCalledTimes(2))
    expect(put.mock.calls[1][1].solver).toBe('Feko')
  })

  it('쓰지 않는 기본 형식은 접어 두고 할 일로 세지 않는다', async () => {
    render(<PurposeSettingsPage />)
    expect(await screen.findByText('분류를 기다리는 형식 1개')).toBeInTheDocument()
    expect(screen.queryByText('광학')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '쓰지 않는 기본 형식 1개 보기' }))
    expect(screen.getByText('광학')).toBeInTheDocument()
  })

  it('목적을 추가하고, 거절되면 창을 닫지 않고 까닭을 말한다', async () => {
    post.mockRejectedValue(new Error('「구조 강도」 목적이 이미 있습니다.'))
    render(<PurposeSettingsPage />)
    fireEvent.click(await screen.findByRole('button', { name: '사용목적 추가' }))
    fireEvent.change(screen.getByLabelText('이름'), { target: { value: '구조강도' } })
    fireEvent.click(screen.getByRole('button', { name: '저장' }))
    expect(await screen.findByText(/이미 있습니다/)).toBeInTheDocument()
    expect(post.mock.calls[0]).toEqual([
      '/fitting/purpose-settings/purposes',
      expect.objectContaining({ label: '구조강도', plastic: true, addon: false }),
    ])
  })

  it('차례를 바꾼다', async () => {
    put.mockResolvedValue({ ...SETTINGS, purposes: [...SETTINGS.purposes].reverse() })
    render(<PurposeSettingsPage />)
    fireEvent.click(await screen.findByRole('button', { name: '낙하 · 충격 위로' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '낙하 · 충격 위로' })).toBeDisabled()
    )
    expect(put).toHaveBeenCalledWith('/fitting/purpose-settings/order', { keys: ['drop', 'static'] })
  })

  it('자료 관리자가 아니면 보기만 한다', async () => {
    user.is_data_manager = false
    render(<PurposeSettingsPage />)
    expect(await screen.findByText('MAT_024')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /분류|고치기|추가/ })).toBeNull()
  })
})
