/** 해석 프로그램 연결 — 받은 플러그인에 이 서버 주소가 실리고, 토큰은 읽기 전용이어야 한다. */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import EasyAbaqusPage from '@/modules/easy/EasyAbaqusPage'
import EasyAnsysPage from '@/modules/easy/EasyAnsysPage'
import EasyHyperMeshPage from '@/modules/easy/EasyHyperMeshPage'

const get = vi.fn()
const post = vi.fn()
const download = vi.fn()

vi.mock('@/shared/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/client')>()),
  api: {
    get: (path: string) => get(path),
    post: (path: string, body: unknown) => post(path, body),
  },
  downloadFile: (path: string, name: string) => download(path, name),
}))

it.each([
  ['HyperMesh', EasyHyperMeshPage, '/fitting/plugins/hypermesh', 'MatNexus_HyperMesh.zip'],
  ['Ansys', EasyAnsysPage, '/fitting/plugins/mechanical', 'MatNexus_Mechanical.py'],
  ['Abaqus', EasyAbaqusPage, '/fitting/plugins/abaqus', 'MatNexus_Abaqus.zip'],
])('%s: 이 서버 주소로 받고, 함께 쓰는 읽기 전용 토큰을 한 번 보여 준다', async (_name, Page, path, file) => {
  get.mockResolvedValue([])
  download.mockResolvedValue(undefined)
  post.mockResolvedValue({ token: 'mnx_pat_abc', pat: {} })
  render(<Page />, { wrapper: MemoryRouter })

  fireEvent.click(screen.getByRole('button', { name: '플러그인 받기' }))
  await waitFor(() =>
    expect(download).toHaveBeenCalledWith(
      `${path}?server=${encodeURIComponent(window.location.origin)}`,
      file
    )
  )
  const issue = screen.getByRole('button', { name: '토큰 발급' })
  await waitFor(() => expect(issue).toBeEnabled())
  fireEvent.click(issue)
  expect(await screen.findByText('mnx_pat_abc')).toBeInTheDocument()
  expect(post).toHaveBeenCalledWith('/auth/tokens', {
    name: 'CAE 플러그인',
    read_only: true,
    expires_in_days: 365,
  })
})

const pat = {
  name: 'HyperMesh',
  read_only: true,
  revoked_at: null,
  expires_at: '2999-01-01T00:00:00Z',
}

it('쓸 수 있는 토큰이 있으면 알리되 발급은 막지 않는다', async () => {
  get.mockResolvedValue([{ ...pat, name: 'HWAX 포털 게이트웨이' }, pat])
  render(<EasyAbaqusPage />, { wrapper: MemoryRouter })
  expect(await screen.findByText(/쓸 수 있는 토큰이 있습니다: HyperMesh/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '토큰 발급' })).toBeEnabled()
})

it('폐기 · 만료 · 쓰기 가능 · 다른 용도의 토큰은 세지 않는다', async () => {
  const answer = Promise.resolve([
    { ...pat, revoked_at: '2026-01-01T00:00:00Z' },
    { ...pat, expires_at: '2020-01-01T00:00:00Z' },
    { ...pat, read_only: false },
    { ...pat, name: 'HWAX 포털 게이트웨이' },
  ])
  get.mockReturnValue(answer)
  render(<EasyAbaqusPage />, { wrapper: MemoryRouter })
  await act(async () => {
    await answer
  })
  expect(screen.queryByText(/쓸 수 있는 토큰이 있습니다/)).toBeNull()
})
