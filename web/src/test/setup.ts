import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// 仅 jsdom 环境（组件测试）需要的补丁；node 环境的单测直接跳过
if (typeof window !== 'undefined') {
  afterEach(() => cleanup())

  // antd 响应式组件依赖 matchMedia
  if (!window.matchMedia) {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }),
    })
  }

  // antd 尺寸观测依赖 ResizeObserver
  if (!window.ResizeObserver) {
    window.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  }

  // jsdom 不实现带伪元素的 getComputedStyle（antd 滚动条检测会调用），忽略伪元素参数
  const rawGetComputedStyle = window.getComputedStyle.bind(window)
  window.getComputedStyle = (elt: Element) => rawGetComputedStyle(elt)

  // jsdom 未实现 scrollTo
  window.scrollTo = (() => {}) as typeof window.scrollTo
}
