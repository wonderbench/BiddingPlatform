import { App } from 'antd'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CostReportData, ProjectCostItem } from '../../../api/client'
import * as client from '../../../api/client'
import { CostPanel } from './CostPanel'

vi.mock('../../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/client')>()),
  fetchCostReport: vi.fn(),
  listModelPrices: vi.fn(),
  setProjectBudget: vi.fn(),
}))

vi.mock('../../../contexts/useAuth', () => ({
  useAuth: () => ({ user: { id: 'u1', role: 'admin' } }),
}))

const reportMock = vi.mocked(client.fetchCostReport)

function item(over: Partial<ProjectCostItem>): ProjectCostItem {
  return {
    project_id: 'p-0000000',
    title: '项目',
    owner_username: 'zhang',
    budget_cny: null,
    est_cost_cny: 1,
    cost_status: 'priced',
    over_budget: false,
    calls: 3,
    prompt_tokens: 1000,
    completion_tokens: 500,
    total_tokens: 1500,
    unpriced_tokens: 0,
    reached_export: true,
    top_operation: 'rewrite_chapter',
    by_operation: [
      { key: 'rewrite_chapter', calls: 2, prompt_tokens: 800, completion_tokens: 400, total_tokens: 1200, est_cost_cny: 0.8, cost_status: 'priced' },
      { key: 'gen_plan', calls: 1, prompt_tokens: 200, completion_tokens: 100, total_tokens: 300, est_cost_cny: null, cost_status: 'unpriced' },
    ],
    by_model: [
      { key: 'deepseek-v4-flash', calls: 3, prompt_tokens: 1000, completion_tokens: 500, total_tokens: 1500, est_cost_cny: 1, cost_status: 'priced' },
    ],
    ...over,
  }
}

const report: CostReportData = {
  from_ts: null,
  to_ts: null,
  unpriced_models: ['kimi-x'],
  baseline: { median_cny: 4.5, p90_cny: 12, project_count: 3, excluded_unpriced_count: 1 },
  projects: [
    item({ project_id: 'p-a', title: '甲项目', est_cost_cny: 12.5, total_tokens: 2000, over_budget: true, budget_cny: 10 }),
    item({ project_id: 'p-b', title: '乙项目', est_cost_cny: null, cost_status: 'unpriced', total_tokens: 9000 }),
    item({ project_id: 'p-c', title: '丙项目', est_cost_cny: 3, cost_status: 'partial', total_tokens: 500 }),
  ],
}

function renderPanel() {
  render(
    <App>
      <CostPanel />
    </App>,
  )
}

/** 表体中各项目标题的当前顺序。 */
function projectOrder(): string[] {
  return Array.from(document.querySelectorAll('.ant-table-tbody tr.ant-table-row')).map(
    (tr) => tr.querySelector('td')?.textContent ?? '',
  )
}

describe('CostPanel', () => {
  beforeEach(() => {
    reportMock.mockResolvedValue(report)
    vi.mocked(client.listModelPrices).mockResolvedValue([])
  })
  afterEach(() => vi.clearAllMocks())

  it('基线卡片：中位数 / P90 / 计入项目数，并提示未定价模型与被排除的项目数', async () => {
    renderPanel()
    expect(await screen.findByText('¥4.50')).toBeInTheDocument()
    expect(screen.getByText('¥12.00')).toBeInTheDocument()
    expect(screen.getByText(/另 1 个因未定价未计入/)).toBeInTheDocument()
    expect(screen.getByText(/以下模型尚未配置单价.*kimi-x/)).toBeInTheDocument()
  })

  it('基线为空（无已定价项目）时显示「未定价」而不是 ¥0.00', async () => {
    reportMock.mockResolvedValue({
      ...report,
      baseline: { median_cny: null, p90_cny: null, project_count: 0, excluded_unpriced_count: 2 },
    })
    renderPanel()
    await screen.findByText('单份标书成本（中位数）')
    await waitFor(() => expect(screen.getAllByText('未定价').length).toBeGreaterThanOrEqual(2))
    expect(screen.queryByText('¥0.00')).not.toBeInTheDocument()
  })

  it('项目表：未定价项目显示「未定价」，部分未定价与超预算有标记', async () => {
    renderPanel()
    await screen.findByText('甲项目')
    const rows = Array.from(document.querySelectorAll('.ant-table-tbody tr.ant-table-row'))
    const byTitle = (t: string) => rows.find((r) => r.textContent?.startsWith(t)) as HTMLElement
    expect(within(byTitle('乙项目')).getByText('未定价')).toBeInTheDocument()
    expect(within(byTitle('丙项目')).getByText('部分未定价')).toBeInTheDocument()
    expect(within(byTitle('甲项目')).getByText('超预算')).toBeInTheDocument()
  })

  it('按 Token 排序：升序后再降序，顺序随之变化', async () => {
    renderPanel()
    await screen.findByText('甲项目')
    const header = screen.getByRole('columnheader', { name: /^Token/ })
    await userEvent.click(header)
    await waitFor(() => expect(projectOrder()).toEqual(['丙项目', '甲项目', '乙项目']))
    await userEvent.click(header)
    await waitFor(() => expect(projectOrder()).toEqual(['乙项目', '甲项目', '丙项目']))
  })

  it('预估成本排序：默认降序，升降序下未定价项目都排在已定价之后', async () => {
    renderPanel()
    await screen.findByText('甲项目')
    expect(projectOrder()).toEqual(['甲项目', '丙项目', '乙项目'])
    // 降序 -> 取消排序 -> 升序
    const header = screen.getByRole('columnheader', { name: /^预估成本/ })
    await userEvent.click(header)
    await userEvent.click(header)
    await waitFor(() => expect(projectOrder()).toEqual(['丙项目', '甲项目', '乙项目']))
  })

  it('点击项目行：下钻抽屉展示按环节 / 按模型拆分，含未定价环节', async () => {
    renderPanel()
    await userEvent.click(await screen.findByText('甲项目'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('按环节')).toBeInTheDocument()
    expect(within(dialog).getByText('按模型')).toBeInTheDocument()
    expect(within(dialog).getByText('章节重写')).toBeInTheDocument()
    expect(within(dialog).getByText('方案生成')).toBeInTheDocument()
    expect(within(dialog).getByText('未定价')).toBeInTheDocument()
    expect(within(dialog).getByText('deepseek-v4-flash')).toBeInTheDocument()
  })
})
