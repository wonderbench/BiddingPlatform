import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

/** 与 vite.config 解耦，避免 defineConfig(test) 触发 tsc -b 类型错误 */
export default defineConfig({
  plugins: [react()],
  define: { __VDITOR_VERSION__: JSON.stringify('test') },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
    // .tsx 组件测试跑在 jsdom；纯逻辑 .ts 单测保持 node
    environmentMatchGlobs: [['src/**/*.test.tsx', 'jsdom']],
    setupFiles: ['./src/test/setup.ts'],
  },
})
