/** HyperMesh 연결 — 받은 꾸러미에 이 서버 주소가 실리고, 토큰은 읽기 전용이어야 한다. */

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import EasyHyperMeshPage from '@/modules/easy/EasyHyperMeshPage'

const post = vi.fn()
const download = vi.fn()

vi.mock('@/shared/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/client')>()),
  api: { post: (path: string, body: unknown) => post(path, body) },
  downloadFile: (path: string, name: string) => download(path, name),
}))

it('이 서버 주소로 꾸러미를 받고, 읽기 전용 토큰을 한 번 보여 준다', async () => {
  download.mockResolvedValue(undefined)
  post.mockResolvedValue({ token: 'mnx_pat_abc', pat: { name: 'HyperMesh' } })
  render(<EasyHyperMeshPage />, { wrapper: MemoryRouter })

  fireEvent.click(screen.getByRole('button', { name: '플러그인 받기' }))
  await waitFor(() =>
    expect(download).toHaveBeenCalledWith(
      `/fitting/plugins/hypermesh?server=${encodeURIComponent(window.location.origin)}`,
      'MatNexus_HyperMesh.zip'
    )
  )
  const issue = screen.getByRole('button', { name: '토큰 발급' })
  await waitFor(() => expect(issue).toBeEnabled())
  fireEvent.click(issue)
  expect(await screen.findByText('mnx_pat_abc')).toBeInTheDocument()
  expect(post).toHaveBeenCalledWith('/auth/tokens', {
    name: 'HyperMesh',
    read_only: true,
    expires_in_days: 365,
  })
})
