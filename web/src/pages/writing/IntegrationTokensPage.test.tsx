import { App } from 'antd'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import * as client from '../../api/client'
import { IntegrationTokensPage } from './IntegrationTokensPage'

vi.mock('../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/client')>()),
  listIntegrationTokens: vi.fn().mockResolvedValue([]),
  createIntegrationToken: vi.fn(),
}))

describe('IntegrationTokensPage', () => {
  it('必填项为空时点击签发：只显示字段错误，不调用接口，也不产生未处理的 Promise 拒绝', async () => {
    const user = userEvent.setup()
    render(
      <App>
        <MemoryRouter initialEntries={['/bids/p1/integrations']}>
          <Routes>
            <Route path="/bids/:id/integrations" element={<IntegrationTokensPage />} />
          </Routes>
        </MemoryRouter>
      </App>,
    )

    await user.click(await screen.findByRole('button', { name: /签发令牌/ }))

    expect(await screen.findByText('请输入用途名称')).toBeInTheDocument()
    expect(client.createIntegrationToken).not.toHaveBeenCalled()
  })
})
