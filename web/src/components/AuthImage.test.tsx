import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/client', () => ({
  fetchAuthedBlobUrl: vi.fn(),
}))

import { fetchAuthedBlobUrl } from '../api/client'
import { AuthImage } from './AuthImage'

const revoke = vi.fn()

describe('AuthImage', () => {
  beforeEach(() => {
    vi.mocked(fetchAuthedBlobUrl).mockReset()
    revoke.mockReset()
    URL.revokeObjectURL = revoke
  })

  it('直链 src 直接渲染，不发起鉴权拉取', () => {
    render(<AuthImage src="data:image/png;base64,AA==" alt="x" />)
    expect(screen.getByAltText('x')).toHaveAttribute('src', 'data:image/png;base64,AA==')
    expect(fetchAuthedBlobUrl).not.toHaveBeenCalled()
  })

  it('src 切换：旧图立即让位给占位，新图到达后展示，旧 blob 被回收', async () => {
    vi.mocked(fetchAuthedBlobUrl).mockImplementation(async (s: string) => `blob:${s}`)
    const { rerender } = render(<AuthImage src="/api/v1/a" alt="img" />)
    await waitFor(() => expect(screen.getByAltText('img')).toHaveAttribute('src', 'blob:/api/v1/a'))

    let release: (u: string) => void = () => {}
    vi.mocked(fetchAuthedBlobUrl).mockImplementation(
      () => new Promise<string>((r) => (release = r)),
    )
    rerender(<AuthImage src="/api/v1/b" alt="img" />)
    expect(screen.queryByRole('img')).toBeNull()
    expect(revoke).toHaveBeenCalledWith('blob:/api/v1/a')

    release('blob:/api/v1/b')
    await waitFor(() => expect(screen.getByAltText('img')).toHaveAttribute('src', 'blob:/api/v1/b'))
  })
})
