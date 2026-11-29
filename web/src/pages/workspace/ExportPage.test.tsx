import { message } from 'antd'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExportPreflightPublic } from '../../api/client'
import * as client from '../../api/client'
import { ExportPage } from './ExportPage'
import { ExportQcGate } from './ExportQcGate'

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  fetchProject: vi.fn(),
  getExportPrefs: vi.fn(),
  getExportPreflight: vi.fn(),
  listProjectExports: vi.fn(),
  confirmWrite: vi.fn(),
  startProjectExport: vi.fn(),
  waitJobTerminalViaSse: vi.fn(),
  pollExportUntilDone: vi.fn(),
}))

const preflightMock = vi.mocked(client.getExportPreflight)
const startMock = vi.mocked(client.startProjectExport)

function preflight(qcErrors: number): ExportPreflightPublic {
  return {
    can_export: qcErrors === 0,
    qc_error_count: qcErrors,
    checks: [
      { id: 'outline', ok: true, message: '目录已保存' },
      { id: 'content', ok: true, message: '正文已生成' },
      ...(qcErrors ? [{ id: 'qc', ok: false, message: `全文质检发现严重问题 ${qcErrors} 处` }] : []),
    ],
  }
}

function renderPage() {
  render(
    <MemoryRouter initialEntries={['/bids/p1/export']}>
      <Routes>
        <Route path="/bids/:id/export" element={<ExportPage />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('ExportQcGate', () => {
  it('无严重问题时不渲染；有问题时勾选触发回调', async () => {
    const onChange = vi.fn()
    const { rerender } = render(
      <ExportQcGate qcErrorCount={0} acknowledged={false} onAcknowledgedChange={onChange} />,
    )
    expect(screen.queryByText('仍要导出')).not.toBeInTheDocument()

    rerender(<ExportQcGate qcErrorCount={3} acknowledged={false} onAcknowledgedChange={onChange} />)
    expect(screen.getByText('全文质检发现严重问题 3 处')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: '仍要导出' }))
    expect(onChange).toHaveBeenCalledWith(true)
  })
})

describe('ExportPage 质检门禁', () => {
  beforeEach(() => {
    vi.mocked(client.fetchProject).mockResolvedValue({ title: '示例标书' } as never)
    vi.mocked(client.getExportPrefs).mockResolvedValue({ options: {} } as never)
    vi.mocked(client.listProjectExports).mockResolvedValue({ items: [] } as never)
    vi.mocked(client.confirmWrite).mockResolvedValue(undefined as never)
    vi.mocked(client.waitJobTerminalViaSse).mockResolvedValue({} as never)
    vi.mocked(client.pollExportUntilDone).mockResolvedValue({ status: 'done' } as never)
    startMock.mockResolvedValue({ export_id: 'e1', job_id: 'j1' } as never)
  })
  afterEach(async () => {
    // 页面使用静态 message（独立 React root）：先卸载、销毁，再在 act 内等调度收尾，
    // 避免调度任务在 jsdom 环境销毁后才触发
    cleanup()
    message.destroy()
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 100))
    })
    vi.clearAllMocks()
  })

  it('存在严重质检问题：未勾选「仍要导出」时不可导出，勾选后带 acknowledge_qc_errors 提交', async () => {
    preflightMock.mockResolvedValue(preflight(2))
    renderPage()
    const exportBtn = await screen.findByRole('button', { name: /开始导出/ })
    await waitFor(() => expect(exportBtn).toBeDisabled())
    expect(startMock).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('checkbox', { name: '仍要导出' }))
    await waitFor(() => expect(exportBtn).toBeEnabled())
    await userEvent.click(exportBtn)

    await waitFor(() => expect(startMock).toHaveBeenCalledTimes(1))
    expect(startMock.mock.calls[0][0]).toBe('p1')
    expect(startMock.mock.calls[0][1]).toMatchObject({ acknowledge_qc_errors: true })
  })

  it('无严重问题：直接导出，acknowledge_qc_errors 为 false', async () => {
    preflightMock.mockResolvedValue(preflight(0))
    renderPage()
    const exportBtn = await screen.findByRole('button', { name: /开始导出/ })
    await waitFor(() => expect(exportBtn).toBeEnabled())
    expect(screen.queryByRole('checkbox', { name: '仍要导出' })).not.toBeInTheDocument()
    await userEvent.click(exportBtn)
    await waitFor(() => expect(startMock).toHaveBeenCalledTimes(1))
    expect(startMock.mock.calls[0][1]).toMatchObject({ acknowledge_qc_errors: false })
  })
})
