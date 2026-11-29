import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { PlanMarkdownPreview } from './PlanMarkdownPreview'

describe('PlanMarkdownPreview', () => {
  it('h1-h3 按文档顺序带 plan-outline-N，重渲染后编号不累加', () => {
    const md = '# 一\n\n正文\n\n## 二\n\n### 三\n\n#### 四（不编号）'
    const { container, rerender } = render(<PlanMarkdownPreview content={md} />)
    const ids = () => Array.from(container.querySelectorAll('[id]')).map((e) => e.id)
    expect(ids()).toEqual(['plan-outline-0', 'plan-outline-1', 'plan-outline-2'])
    rerender(<PlanMarkdownPreview content={md + '\n'} />)
    expect(ids()).toEqual(['plan-outline-0', 'plan-outline-1', 'plan-outline-2'])
  })
})
