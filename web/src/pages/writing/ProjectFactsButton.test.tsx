import { App } from 'antd'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ProjectFactPublic } from '../../api/client'
import * as client from '../../api/client'
import { ProjectFactsButton } from './ProjectFactsButton'

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  listProjectFacts: vi.fn(),
  patchProjectFact: vi.fn(),
  resolveProjectFact: vi.fn(),
}))

const listMock = vi.mocked(client.listProjectFacts)
const patchMock = vi.mocked(client.patchProjectFact)
const resolveMock = vi.mocked(client.resolveProjectFact)

function fact(over: Partial<ProjectFactPublic> = {}): ProjectFactPublic {
  return {
    id: 'f1',
    project_id: 'p1',
    fact_key: 'duration',
    fact_value: '180 日历天',
    scope: 'project',
    status: 'extracted',
    revision: 1,
    source_anchor: null,
    source_file_id: null,
    updated_at: null,
    ...over,
  }
}

const conflictFact = fact({
  id: 'f2',
  fact_key: 'budget',
  fact_value: '500 万元',
  status: 'conflict',
  candidates: [
    {
      id: 'c1',
      candidate_value: '480 万元',
      source_kind: 'addendum',
      source_label: '补遗 1',
      source_file_name: '补遗1.pdf',
      source_file_id: null,
      source_anchor: null,
    },
  ],
})

function renderButton() {
  return render(
    <App>
      <ProjectFactsButton projectId="p1" />
    </App>,
  )
}

async function openDrawer(facts: ProjectFactPublic[]) {
  listMock.mockResolvedValue({ items: facts })
  renderButton()
  await userEvent.click(await screen.findByRole('button', { name: /项目事实/ }))
  return screen.findByRole('dialog')
}

describe('ProjectFactsButton', () => {
  afterEach(() => vi.clearAllMocks())

  it('角标：有冲突时显示冲突数，否则显示待确认数', async () => {
    listMock.mockResolvedValue({ items: [fact(), fact({ id: 'f3' }), conflictFact] })
    const first = renderButton()
    // 1 个冲突优先于 2 个待确认
    await waitFor(() => expect(document.querySelector('.ant-badge-count')).toHaveTextContent('1'))
    first.unmount()

    listMock.mockResolvedValue({ items: [fact(), fact({ id: 'f3' })] })
    renderButton()
    await waitFor(() => expect(document.querySelector('.ant-badge-count')).toHaveTextContent('2'))
  })

  it('确认事实：以 status=confirmed 调用 patch，并更新为已确认', async () => {
    patchMock.mockResolvedValue(fact({ status: 'confirmed', revision: 2 }))
    const dialog = await openDrawer([fact()])
    await userEvent.click(within(dialog).getByRole('button', { name: /确\s*认/ }))
    expect(patchMock).toHaveBeenCalledWith('p1', 'f1', { status: 'confirmed' })
    expect(await within(dialog).findByText('已确认')).toBeInTheDocument()
  })

  it('修改值并保存：提交新值并同时确认', async () => {
    patchMock.mockResolvedValue(fact({ fact_value: '200 日历天', status: 'confirmed', revision: 2 }))
    const dialog = await openDrawer([fact()])
    await userEvent.click(within(dialog).getByRole('button', { name: /修\s*改/ }))
    const box = within(dialog).getByRole('textbox')
    await userEvent.clear(box)
    await userEvent.type(box, '200 日历天')
    await userEvent.click(within(dialog).getByRole('button', { name: /保存并确认/ }))
    expect(patchMock).toHaveBeenCalledWith('p1', 'f1', {
      fact_value: '200 日历天',
      status: 'confirmed',
    })
    expect(await within(dialog).findByText('200 日历天')).toBeInTheDocument()
  })

  it('冲突事实：并排展示当前值与候选，采用候选发送 candidate_id', async () => {
    resolveMock.mockResolvedValue(
      fact({ id: 'f2', fact_key: 'budget', fact_value: '480 万元', status: 'confirmed', revision: 2 }),
    )
    const dialog = await openDrawer([conflictFact])
    expect(within(dialog).getByText('500 万元')).toBeInTheDocument()
    expect(within(dialog).getByText('480 万元')).toBeInTheDocument()
    expect(within(dialog).getByText('补遗通常以最新为准')).toBeInTheDocument()

    await userEvent.click(within(dialog).getByRole('button', { name: /采用此值/ }))
    expect(resolveMock).toHaveBeenCalledWith('p1', 'f2', { candidate_id: 'c1' })
  })

  it('冲突事实：保留当前与自定义（去空白、空值不可提交）', async () => {
    resolveMock.mockResolvedValue(conflictFact)
    const dialog = await openDrawer([conflictFact])
    await userEvent.click(within(dialog).getByRole('button', { name: /保留当前/ }))
    expect(resolveMock).toHaveBeenLastCalledWith('p1', 'f2', { keep_current: true })

    await userEvent.click(within(dialog).getByRole('button', { name: /自定\s*义/ }))
    const box = within(dialog).getByRole('textbox')
    await userEvent.clear(box)
    expect(within(dialog).getByRole('button', { name: /确\s*认/ })).toBeDisabled()
    await userEvent.type(box, '  490 万元  ')
    await userEvent.click(within(dialog).getByRole('button', { name: /确\s*认/ }))
    expect(resolveMock).toHaveBeenLastCalledWith('p1', 'f2', { custom_value: '490 万元' })
  })
})
