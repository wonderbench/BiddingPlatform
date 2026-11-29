import { App } from 'antd'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProjectSnapshot } from '../../api/client'
import * as client from '../../api/client'
import { RollbackHistoryButton } from './RollbackHistoryButton'

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  listRevisionSnapshots: vi.fn(),
  restoreRevisionSnapshot: vi.fn(),
}))

const listMock = vi.mocked(client.listRevisionSnapshots)
const restoreMock = vi.mocked(client.restoreRevisionSnapshot)

function snap(over: Partial<ProjectSnapshot> = {}): ProjectSnapshot {
  return {
    id: 'snap-1',
    from_step: 'write',
    to_step: 'outline',
    reason: 'rollback',
    created_at: '2026-01-02T03:04:05',
    actor_user_id: null,
    outline_nodes: 12,
    chapters: 5,
    chapters_with_content: 3,
    has_plan: true,
    ...over,
  }
}

function renderButton() {
  return render(
    <App>
      <RollbackHistoryButton projectId="p1" />
    </App>,
  )
}

describe('RollbackHistoryButton', () => {
  const assign = vi.fn()

  beforeEach(() => {
    vi.stubGlobal('location', { ...window.location, assign })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it('lists snapshots returned by the API', async () => {
    listMock.mockResolvedValue({
      items: [snap(), snap({ id: 'snap-2', reason: 'pre_restore', from_step: 'plan', to_step: 'write', outline_nodes: 7, chapters_with_content: 1 })],
      keep_limit: 10,
    })
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: /回退历史/ }))

    expect(await screen.findByText('回退前')).toBeInTheDocument()
    expect(screen.getByText('恢复前')).toBeInTheDocument()
    expect(screen.getByText('目录 12 节')).toBeInTheDocument()
    expect(screen.getByText('正文 3/5 章')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: '恢 复' })).toHaveLength(2)
    expect(listMock).toHaveBeenCalledWith('p1')
  })

  it('shows empty state when there are no snapshots', async () => {
    listMock.mockResolvedValue({ items: [], keep_limit: 10 })
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: /回退历史/ }))
    expect(await screen.findByText('暂无回退记录')).toBeInTheDocument()
  })

  it('restore confirm calls restoreRevisionSnapshot with project and snapshot ids, then reloads', async () => {
    listMock.mockResolvedValue({ items: [snap({ id: 'snap-9' })], keep_limit: 10 })
    restoreMock.mockResolvedValue({
      project_id: 'p1',
      snapshot_id: 'snap-9',
      restored_step: 'outline',
      pre_restore_snapshot_id: 'pre-1',
      cancelled_jobs: 0,
      restored_outline_nodes: 12,
      skipped_refs: 0,
    } as Awaited<ReturnType<typeof client.restoreRevisionSnapshot>>)
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: /回退历史/ }))
    await userEvent.click(await screen.findByRole('button', { name: '恢 复' }))

    expect((await screen.findAllByText(/恢复到「方案正文」时的状态/)).length).toBeGreaterThan(0)
    expect(restoreMock).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /确认恢复/ }))

    await waitFor(() => expect(restoreMock).toHaveBeenCalledWith('p1', 'snap-9'))
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/bids/p1/outline'))
  })

  async function openAndRestore() {
    listMock.mockResolvedValue({ items: [snap({ id: 'snap-9' })], keep_limit: 10 })
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: /回退历史/ }))
    await userEvent.click(await screen.findByRole('button', { name: '恢 复' }))
    await userEvent.click(await screen.findByRole('button', { name: /确认恢复/ }))
  }

  it('lot_unknown: asks for a second confirmation and retries with the flag', async () => {
    restoreMock
      .mockRejectedValueOnce(new client.ApiError('未记录所属标段', 40922, 409, { reason: 'lot_unknown' }))
      .mockResolvedValueOnce({ restored_step: 'outline', skipped_refs: 0 } as Awaited<
        ReturnType<typeof client.restoreRevisionSnapshot>
      >)
    await openAndRestore()

    expect((await screen.findAllByText('该快照未记录所属标段')).length).toBeGreaterThan(0)
    expect(restoreMock).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByRole('button', { name: /仍要恢复/ }))

    await waitFor(() => expect(restoreMock).toHaveBeenLastCalledWith('p1', 'snap-9', true))
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/bids/p1/outline'))
  })

  it('lot_mismatch: only shows the message, no second confirm', async () => {
    restoreMock.mockRejectedValueOnce(
      new client.ApiError('该快照属于「甲标段」，当前为「乙标段」', 40922, 409, { reason: 'lot_mismatch' }),
    )
    await openAndRestore()

    expect(await screen.findByText(/该快照属于「甲标段」/)).toBeInTheDocument()
    expect(screen.queryByText('该快照未记录所属标段')).not.toBeInTheDocument()
    expect(restoreMock).toHaveBeenCalledTimes(1)
    expect(assign).not.toHaveBeenCalled()
  })
})
