import { App } from 'antd'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChapterPublic, OutlineNodePublic, ProposalPreview } from '../../../api/client'
import * as client from '../../../api/client'
import { ImportProposalButton } from './ImportProposalButton'
import { ProposalPendingDrawer } from './ProposalPendingDrawer'

vi.mock('../../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/client')>()),
  previewProposalMapping: vi.fn(),
  importProposalMarkdown: vi.fn(),
  listProposalPending: vi.fn(),
  attachProposalPending: vi.fn(),
  discardProposalPending: vi.fn(),
}))

const previewMock = vi.mocked(client.previewProposalMapping)
const importMock = vi.mocked(client.importProposalMarkdown)
const listPendingMock = vi.mocked(client.listProposalPending)
const attachMock = vi.mocked(client.attachProposalPending)
const discardMock = vi.mocked(client.discardProposalPending)

const preview: ProposalPreview = {
  sections: [
    { index: 1, level: 2, title: '来源甲', body_chars: 120 },
    { index: 2, level: 2, title: '来源乙', body_chars: 80 },
    { index: 3, level: 2, title: '来源丙', body_chars: 60 },
  ],
  unmatched_sections: [{ index: 3, level: 2, title: '来源丙', body_chars: 60 }],
  leaves: [
    {
      outline_node_id: 'n1',
      chapter_id: 'c1',
      chapter_version: 1,
      title: '叶子一',
      status: 'matched',
      section_index: 1,
      confidence: 0.95,
      existing_chars: 0,
    },
    {
      outline_node_id: 'n2',
      chapter_id: 'c2',
      chapter_version: 4,
      title: '叶子二',
      status: 'conflict',
      section_index: 2,
      confidence: 0.8,
      existing_chars: 50,
    },
    {
      outline_node_id: 'n3',
      chapter_id: 'c3',
      chapter_version: 1,
      title: '叶子三',
      status: 'unmatched_leaf',
      section_index: null,
      existing_chars: 0,
    },
  ],
}

async function openPreview(onImported = vi.fn()) {
  previewMock.mockResolvedValue(preview)
  render(
    <App>
      <ImportProposalButton projectId="p1" onImported={onImported} />
    </App>,
  )
  await userEvent.click(screen.getByRole('button', { name: /导入成稿/ }))
  const dialog = await screen.findByRole('dialog')
  await userEvent.type(within(dialog).getByRole('textbox'), '# 来源甲')
  await userEvent.click(within(dialog).getByRole('button', { name: /预览映射/ }))
  await within(dialog).findByText('叶子一')
  return { dialog, onImported }
}

/** antd Select 在 jsdom 中通过 mouseDown 展开，再点击下拉项。 */
async function chooseOption(select: HTMLElement, label: string) {
  fireEvent.mouseDown(select)
  const option = await waitFor(() => {
    const el = Array.from(document.querySelectorAll('.ant-select-item-option')).find(
      (n) => n.getAttribute('title') === label,
    )
    if (!el) throw new Error(`option ${label} not found`)
    return el
  })
  fireEvent.click(option)
}

describe('ImportProposalButton', () => {
  afterEach(() => vi.clearAllMocks())

  it('预览表展示已匹配 / 内容冲突 / 无来源三类行', async () => {
    const { dialog } = await openPreview()
    expect(within(dialog).getByText('已匹配')).toBeInTheDocument()
    expect(within(dialog).getByText('内容冲突')).toBeInTheDocument()
    expect(within(dialog).getByText('无来源')).toBeInTheDocument()
    // 冲突行默认保留原内容，未冲突行显示「空白」
    expect(within(dialog).getByText('保留原内容')).toBeInTheDocument()
    expect(within(dialog).getAllByText('空白')).toHaveLength(2)
    expect(within(dialog).getByText(/未对应目录的 1 节（来源丙）/)).toBeInTheDocument()
  })

  it('冲突行选择「用原文覆盖」：apply 载荷带 overwrite，其余保持 keep，且跳过未选来源的叶子', async () => {
    importMock.mockResolvedValue({ matched: 2, skipped_conflicts: [], pending_added: 1 } as never)
    const { dialog, onImported } = await openPreview()
    const overwriteSelect = within(dialog).getByText('保留原内容').closest('.ant-select') as HTMLElement
    await chooseOption(within(overwriteSelect).getByRole('combobox'), '用原文覆盖')
    await userEvent.click(within(dialog).getByRole('button', { name: /确认导入/ }))

    await waitFor(() => expect(importMock).toHaveBeenCalledTimes(1))
    expect(importMock).toHaveBeenCalledWith('p1', '# 来源甲', [
      { outline_node_id: 'n1', section_index: 1, expected_version: 1, on_conflict: 'keep' },
      { outline_node_id: 'n2', section_index: 2, expected_version: 4, on_conflict: 'overwrite' },
    ])
    await waitFor(() => expect(onImported).toHaveBeenCalledTimes(1))
  })

  it('同一来源章节被两个叶子选中：拦截提交', async () => {
    const { dialog } = await openPreview()
    // 给第三个叶子（第 4 个下拉：叶子二多一个冲突策略下拉）也选「来源甲」（已被叶子一占用）
    const selects = within(dialog).getAllByRole('combobox')
    await chooseOption(selects[3], '来源甲')
    await userEvent.click(within(dialog).getByRole('button', { name: /确认导入/ }))
    expect(await screen.findByText(/同一来源章节只能对应一个目录叶子/)).toBeInTheDocument()
    expect(importMock).not.toHaveBeenCalled()
  })
})

describe('ProposalPendingDrawer', () => {
  const tree = [
    {
      id: 'n-parent',
      title: '第一章',
      children: [{ id: 'n-leaf', title: '叶子章节', children: [] }],
    },
  ] as unknown as OutlineNodePublic[]
  const chapterByNode = new Map<string, ChapterPublic>([
    ['n-leaf', { id: 'c-leaf', version: 7, content_md: '', content_chars: 0 } as unknown as ChapterPublic],
  ])
  const pending = {
    items: [{ id: 'pd1', title: '遗留章节', level: 2, content_md: '遗留正文', created_at: '2026-01-01' }],
  }

  async function openDrawer(onChanged = vi.fn()) {
    listPendingMock.mockResolvedValue(pending)
    render(
      <App>
        <ProposalPendingDrawer
          projectId="p1"
          tree={tree}
          chapterByNode={chapterByNode}
          onChanged={onChanged}
        />
      </App>,
    )
    await userEvent.click(screen.getByRole('button', { name: /待处理区/ }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByText('遗留章节')
    return { dialog, onChanged }
  }

  afterEach(() => vi.clearAllMocks())

  it('未选目标章节时「挂到章节」不可点', async () => {
    const { dialog } = await openDrawer()
    expect(within(dialog).getByRole('button', { name: /挂到章节/ })).toBeDisabled()
    expect(attachMock).not.toHaveBeenCalled()
  })

  it('挂到章节：带章节当前版本号提交并通知刷新', async () => {
    attachMock.mockResolvedValue({ matched: 1 } as never)
    const { dialog, onChanged } = await openDrawer()
    const tsSelect = dialog.querySelector('.ant-tree-select') as HTMLElement
    fireEvent.mouseDown(within(tsSelect).getByRole('combobox'))
    const node = await waitFor(() => {
      const el = document.querySelector('.ant-select-tree-node-content-wrapper[title="叶子章节"]')
      if (!el) throw new Error('tree node not found')
      return el
    })
    fireEvent.click(node)
    await userEvent.click(within(dialog).getByRole('button', { name: /挂到章节/ }))
    await waitFor(() => expect(attachMock).toHaveBeenCalledTimes(1))
    expect(attachMock).toHaveBeenCalledWith('p1', 'pd1', {
      outline_node_id: 'n-leaf',
      expected_version: 7,
      mode: 'replace',
    })
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
  })

  it('丢弃：二次确认后调用 discard 并重新拉取列表', async () => {
    discardMock.mockResolvedValue(null)
    const { dialog } = await openDrawer()
    await userEvent.click(within(dialog).getByRole('button', { name: /丢\s*弃/ }))
    listPendingMock.mockResolvedValue({ items: [] })
    const confirm = await waitFor(() => {
      const btn = document.querySelector('.ant-popconfirm .ant-btn-primary')
      if (!btn) throw new Error('popconfirm not shown')
      return btn as HTMLElement
    })
    await userEvent.click(confirm)
    await waitFor(() => expect(discardMock).toHaveBeenCalledWith('p1', 'pd1'))
    expect(await within(dialog).findByText('没有待处理的章节')).toBeInTheDocument()
  })
})
