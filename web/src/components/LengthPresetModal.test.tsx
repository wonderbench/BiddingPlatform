import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { LengthPresetModal } from './LengthPresetModal'

function renderModal(open: boolean) {
  return (
    <LengthPresetModal
      open={open}
      leafCount={10}
      initialMode="fixed"
      initialSegmentWords={1500}
      onCancel={() => {}}
      onOk={() => {}}
    />
  )
}

describe('LengthPresetModal', () => {
  it('重新打开时恢复为入参初值，而不是保留上次的手改', async () => {
    const { rerender } = render(renderModal(true))
    expect(screen.getByText(/固定单段 1600 字/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /智能分配/ }))
    expect(screen.getByText(/智能分配：按评分项权重/)).toBeInTheDocument()

    rerender(renderModal(false))
    rerender(renderModal(true))
    expect(await screen.findByText(/固定单段 1600 字/)).toBeInTheDocument()
  })
})
