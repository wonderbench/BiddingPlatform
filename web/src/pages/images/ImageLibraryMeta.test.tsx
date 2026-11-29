import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { App, Modal, message } from 'antd'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GalleryImagePublic, GalleryPublic } from '../../api/client'
import * as client from '../../api/client'
import { GalleryLibraryPanel } from './ImageLibraryPage'

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  listGalleries: vi.fn(),
  queryGalleryImages: vi.fn(),
  getImageFacets: vi.fn(),
  updateGalleryImage: vi.fn(),
  batchEditImageTags: vi.fn(),
  deleteGalleryImage: vi.fn(),
  listImageUsage: vi.fn(),
}))

// 缩略图走鉴权拉取 blob，测试里无关，直接渲染占位
vi.mock('../../components/AuthImage', () => ({
  AuthImage: ({ alt }: { alt?: string }) => <span data-testid="auth-image">{alt}</span>,
}))

const gallery = {
  id: 'g1',
  name: '我的图库',
  scope: 'user',
  owner_nickname: '张',
  user_id: 'u1',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
} as GalleryPublic

const image = {
  id: 'i1',
  gallery_id: 'g1',
  name: '总平面图',
  size: 2048,
  status: 'ready',
  url: '/api/v1/images/i1/file',
  category: null,
  description: null,
  tags: ['Logo'],
  usage_count: 2,
  content_version: 1,
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
} as GalleryImagePublic

/** 渲染并等列表加载完（Spin 加载态下内容 pointer-events: none，过早点击会失败）。 */
async function renderPanel() {
  render(
    <MemoryRouter>
      <App>
        <GalleryLibraryPanel />
      </App>
    </MemoryRouter>,
  )
  await screen.findByRole('button', { name: '图片详情' })
  await waitFor(() => expect(document.querySelector('.ant-spin-blur')).toBeNull())
}

/** 向 tags 模式 Select 输入标签并回车。 */
async function addTag(select: HTMLElement, text: string) {
  const input = within(select).getByRole('combobox')
  await userEvent.type(input, `${text}{Enter}`)
}

describe('图库元数据', () => {
  beforeEach(() => {
    vi.mocked(client.listGalleries).mockResolvedValue([gallery])
    vi.mocked(client.queryGalleryImages).mockResolvedValue({ items: [image], total: 1 } as never)
    vi.mocked(client.getImageFacets).mockResolvedValue({ tags: [], categories: [] })
    vi.mocked(client.listImageUsage).mockResolvedValue({
      items: [
        {
          chapter_id: 'c1',
          project_id: 'p1',
          project_title: '示例项目',
          chapter_title: '总体布置',
          outline_path: ['第三章', '总体布置'],
        },
      ],
    } as never)
  })
  afterEach(async () => {
    // 静态 Modal.confirm / message 是独立 React root，不随 RTL 卸载：先卸载、销毁，
    // 再在 act 内等其动画/调度收尾，避免调度任务在 jsdom 环境销毁后才触发
    cleanup()
    Modal.destroyAll()
    message.destroy()
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 100))
    })
    vi.clearAllMocks()
  })

  it('编辑标签：小写、合并空白、去重后再 PATCH', async () => {
    vi.mocked(client.updateGalleryImage).mockResolvedValue({ ...image, tags: ['logo', 'site map'] })
    await renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: '图片详情' }))
    const dialog = await screen.findByRole('dialog')
    const tagSelect = dialog.querySelector('#tags') as HTMLElement
    const select = tagSelect.closest('.ant-select') as HTMLElement
    await addTag(select, 'LOGO')
    await addTag(select, 'Site   Map')
    await addTag(select, 'site map')
    await userEvent.click(within(dialog).getByRole('button', { name: /保\s*存/ }))

    await waitFor(() => expect(client.updateGalleryImage).toHaveBeenCalledTimes(1))
    expect(client.updateGalleryImage).toHaveBeenCalledWith('i1', {
      name: '总平面图',
      description: null,
      category: null,
      tags: ['logo', 'site map'],
    })
  })

  it('标签超过 20 字：校验拦截，不发请求', async () => {
    await renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: '图片详情' }))
    const dialog = await screen.findByRole('dialog')
    const select = (dialog.querySelector('#tags') as HTMLElement).closest('.ant-select') as HTMLElement
    await addTag(select, '这是一个明显超过二十个字符限制的非常长的标签文本内容啊')
    await userEvent.click(within(dialog).getByRole('button', { name: /保\s*存/ }))
    expect(await within(dialog).findByText('单个标签最长 20 个字符')).toBeInTheDocument()
    expect(client.updateGalleryImage).not.toHaveBeenCalled()
  })

  it('批量编辑标签：以选中图片 id 调用 batch-tags，标签已规范化', async () => {
    vi.mocked(client.batchEditImageTags).mockResolvedValue([image])
    await renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: /编辑模式/ }))
    const batchBtn = screen.getByRole('button', { name: /批量编辑标签/ })
    expect(batchBtn).toBeDisabled()
    await userEvent.click(screen.getByRole('checkbox', { name: '选择 总平面图' }))
    await userEvent.click(batchBtn)

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('批量编辑标签（1 张）')).toBeInTheDocument()
    const selects = dialog.querySelectorAll('.ant-select')
    await addTag(selects[0] as HTMLElement, 'Urgent')
    await addTag(selects[1] as HTMLElement, 'LOGO')
    await userEvent.click(within(dialog).getByRole('button', { name: /应\s*用/ }))

    await waitFor(() => expect(client.batchEditImageTags).toHaveBeenCalledTimes(1))
    expect(client.batchEditImageTags).toHaveBeenCalledWith({
      image_ids: ['i1'],
      add_tags: ['urgent'],
      remove_tags: ['logo'],
    })
  })

  it('删除被章节引用的图片（40987）：提示后自动打开详情与使用位置', async () => {
    vi.mocked(client.deleteGalleryImage).mockRejectedValue(
      new client.ApiError('图片被章节引用，无法删除', 40987, 409),
    )
    await renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: /编辑模式/ }))
    await userEvent.click(screen.getByRole('button', { name: '删除' }))
    // Modal.confirm 未包 ConfigProvider locale，确认钮为英文 OK
    await userEvent.click(await screen.findByRole('button', { name: 'OK' }))

    await waitFor(() => expect(client.listImageUsage).toHaveBeenCalledWith('i1'))
    const usage = await screen.findByRole('region', { name: '使用位置' })
    expect(await within(usage).findByText('示例项目')).toBeInTheDocument()
    expect(within(usage).getByText('第三章 / 总体布置')).toBeInTheDocument()
  })
})
