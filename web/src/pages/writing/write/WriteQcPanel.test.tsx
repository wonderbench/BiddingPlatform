import { App } from 'antd'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ProjectQcPublic } from '../../../api/client'
import * as client from '../../../api/client'
import { WriteQcPanel } from './WriteQcPanel'

vi.mock('../../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/client')>()),
  runChapterQc: vi.fn(),
  runProjectQc: vi.fn(),
}))

const projectQc = vi.mocked(client.runProjectQc)
const chapterQc = vi.mocked(client.runChapterQc)

// 按钮可访问名含图标 aria-label，用「图标名 + 质检」区分于「全文质检」
const CHAPTER_QC_BUTTON = /^safety-certificate 质\s*检$/

const report:ProjectQcPublic = {
  chapter_count: 3,
  total_findings: 3,
  error_count: 1,
  warning_count: 1,
  info_count: 1,
  chapters: [
    {
      chapter_id: 'ch-warn',
      chapter_title: '施工组织',
      finding_count: 1,
      findings: [{ fingerprint: 'w1', rule_id: 'word_count_low', severity: 'warning', message: '字数偏少' }],
    },
    {
      chapter_id: 'ch-err',
      chapter_title: '工期承诺',
      finding_count: 2,
      findings: [
        { fingerprint: 'i1', rule_id: 'duplicate_paragraph', severity: 'info', message: '段落重复提示' },
        {
          fingerprint: 'e1',
          rule_id: 'fact_duration_conflict',
          severity: 'error',
          message: '工期与项目事实不一致',
          evidence: '工期 200 天',
        },
      ],
    },
    { chapter_id: 'ch-ok', chapter_title: '无问题章节', finding_count: 0, findings: [] },
  ],
}

function renderPanel(onOpenChapter = vi.fn(), currentChapterId: string | null = 'ch-err') {
  render(
    <App>
      <WriteQcPanel projectId="p1" currentChapterId={currentChapterId ?? undefined} onOpenChapter={onOpenChapter} />
    </App>,
  )
  return onOpenChapter
}

describe('WriteQcPanel', () => {
  afterEach(() => vi.clearAllMocks())

  it('全文质检：摘要 + 按章分组，严重问题多的章节靠前，章内按严重度排序', async () => {
    projectQc.mockResolvedValue(report)
    renderPanel()
    await userEvent.click(screen.getByRole('button', { name: /全文质检/ }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('已检查 3 章：严重 1 · 警告 1 · 提示 1')).toBeInTheDocument()
    expect(within(dialog).queryByText('无问题章节')).not.toBeInTheDocument()

    const titles = within(dialog)
      .getAllByText(/^(工期承诺|施工组织)$/)
      .map((n) => n.textContent)
    expect(titles).toEqual(['工期承诺', '施工组织'])
    const issues = within(dialog).getAllByRole('button', { name: /严重|警告|提示/ })
    expect(issues[0]).toHaveTextContent('严重')
    expect(issues[0]).toHaveTextContent('工期与项目事实不一致')
    expect(issues[0]).toHaveTextContent('工期 200 天')
    expect(issues[1]).toHaveTextContent('提示')
  })

  it('点击问题：打开对应章节并关闭抽屉', async () => {
    projectQc.mockResolvedValue(report)
    const onOpen = renderPanel()
    await userEvent.click(screen.getByRole('button', { name: /全文质检/ }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByRole('button', { name: /字数偏少/ }))
    expect(onOpen).toHaveBeenCalledWith('ch-warn')
  })

  it('当前章质检：调用单章接口；无问题时显示空态', async () => {
    chapterQc.mockResolvedValue({ chapter_id: 'ch-err', chapter_title: '工期承诺', finding_count: 0, findings: [] })
    renderPanel()
    await userEvent.click(screen.getByRole('button', { name: CHAPTER_QC_BUTTON }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('未发现问题', { selector: '.ant-empty-description' })).toBeInTheDocument()
    expect(chapterQc).toHaveBeenCalledWith('p1', 'ch-err')
    expect(projectQc).not.toHaveBeenCalled()
  })

  it('未选中章节时「质检」按钮禁用', () => {
    renderPanel(vi.fn(), null)
    expect(screen.getByRole('button', { name: CHAPTER_QC_BUTTON })).toBeDisabled()
  })
})
