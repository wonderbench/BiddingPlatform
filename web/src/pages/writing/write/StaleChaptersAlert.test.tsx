import { App } from 'antd'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChapterPublic } from '../../../api/client'
import * as client from '../../../api/client'
import { StaleChaptersAlert } from './StaleChaptersAlert'

vi.mock('../../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/client')>()),
  rewriteStaleChapters: vi.fn(),
  waitJobTerminal: vi.fn(),
}))

const rewriteMock = vi.mocked(client.rewriteStaleChapters)
const waitMock = vi.mocked(client.waitJobTerminal)

function chapter(over: Partial<ChapterPublic>): ChapterPublic {
  return { id: 'c', content_md: '正文', content_stale: false, ...over } as ChapterPublic
}

const chapters = [
  chapter({ id: 'a', content_stale: true }),
  chapter({ id: 'b', content_stale: true }),
  // 过期但无正文：不计入
  chapter({ id: 'c', content_stale: true, content_md: '  ' }),
  chapter({ id: 'd', content_stale: false }),
]

function renderAlert(list: ChapterPublic[], onDone = vi.fn()) {
  render(
    <App>
      <StaleChaptersAlert projectId="p1" chapters={list} onDone={onDone} />
    </App>,
  )
  return onDone
}

describe('StaleChaptersAlert', () => {
  afterEach(() => vi.clearAllMocks())

  it('无过期章节时不渲染', () => {
    renderAlert([chapter({ id: 'd' })])
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('只统计有正文的过期章节', () => {
    renderAlert(chapters)
    expect(screen.getByText(/2 个章节引用的项目事实已变更/)).toBeInTheDocument()
  })

  it('点击重写：逐个等待 Job 终态后回调 onDone', async () => {
    rewriteMock.mockResolvedValue({ job_ids: ['j1', 'j2'], skipped: [] } as never)
    waitMock.mockResolvedValue({} as never)
    const onDone = renderAlert(chapters)
    await userEvent.click(screen.getByRole('button', { name: /按新事实重写/ }))
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1))
    expect(rewriteMock).toHaveBeenCalledWith('p1')
    expect(waitMock.mock.calls.map((c) => c[0])).toEqual(['j1', 'j2'])
  })

  it('job_ids 为空：展示跳过原因，不等待 Job', async () => {
    rewriteMock.mockResolvedValue({ job_ids: [], skipped: ['章节均已锁定'] } as never)
    const onDone = renderAlert(chapters)
    await userEvent.click(screen.getByRole('button', { name: /按新事实重写/ }))
    expect(await screen.findByText('章节均已锁定')).toBeInTheDocument()
    expect(waitMock).not.toHaveBeenCalled()
    expect(onDone).toHaveBeenCalledTimes(1)
  })
})
