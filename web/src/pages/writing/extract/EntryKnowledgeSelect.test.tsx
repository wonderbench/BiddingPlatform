import { App } from 'antd'
import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as client from '../../../api/client'
import { EntryKnowledgeSelect } from './EntryKnowledgeSelect'

vi.mock('../../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/client')>()),
  listKnowledge: vi.fn(),
  fetchProjectKnowledgePolicy: vi.fn(),
  putProjectKnowledgePolicy: vi.fn(),
}))

const listMock = vi.mocked(client.listKnowledge)
const policyMock = vi.mocked(client.fetchProjectKnowledgePolicy)

afterEach(() => vi.clearAllMocks())

describe('EntryKnowledgeSelect', () => {
  it('加载期间禁用模式切换，完成后按服务端策略回填并通知父级', async () => {
    listMock.mockResolvedValue([])
    policyMock.mockResolvedValue({ mode: 'none', knowledge_ids: [] })
    const onChange = vi.fn()
    render(
      <App>
        <EntryKnowledgeSelect projectId="p1" value={[]} onChange={onChange} />
      </App>,
    )
    const noneRadio = screen.getByRole('radio', { name: '不使用' })
    expect(noneRadio).toBeDisabled()
    await waitFor(() => expect(noneRadio).toBeEnabled())
    expect(noneRadio).toBeChecked()
    expect(onChange).toHaveBeenCalledWith([])
  })

  it('加载失败后仍结束加载态', async () => {
    listMock.mockRejectedValue(new Error('boom'))
    policyMock.mockResolvedValue({ mode: 'auto', knowledge_ids: [] })
    render(
      <App>
        <EntryKnowledgeSelect projectId="p1" value={[]} onChange={vi.fn()} />
      </App>,
    )
    await waitFor(() => expect(screen.getByRole('radio', { name: '自动召回' })).toBeEnabled())
  })
})
