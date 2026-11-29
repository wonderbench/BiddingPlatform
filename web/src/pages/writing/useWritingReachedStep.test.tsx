import { renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as client from '../../api/client'
import { useWritingReachedStep } from './useWritingReachedStep'

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  fetchProject: vi.fn(),
}))

const fetchMock = vi.mocked(client.fetchProject)

afterEach(() => vi.clearAllMocks())

describe('useWritingReachedStep', () => {
  it('无项目 id 时停在提取页且不请求', () => {
    const { result } = renderHook(() => useWritingReachedStep(undefined))
    expect(result.current).toBe('extract')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('按服务端 current_step 恢复，换项目后回落再恢复', async () => {
    fetchMock.mockImplementation(async (id: string) => ({
      current_step: id === 'a' ? 'outline' : 'write',
    }) as never)
    const { result, rerender } = renderHook(({ id }) => useWritingReachedStep(id), {
      initialProps: { id: 'a' as string | undefined },
    })
    expect(result.current).toBe('extract')
    await waitFor(() => expect(result.current).toBe('outline'))
    rerender({ id: 'b' })
    expect(result.current).toBe('extract')
    await waitFor(() => expect(result.current).toBe('write'))
  })

  it('获取失败时保持提取页', async () => {
    fetchMock.mockRejectedValue(new Error('boom'))
    const { result } = renderHook(() => useWritingReachedStep('a'))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(result.current).toBe('extract')
  })
})
