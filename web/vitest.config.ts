import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

/** 与 vite.config 解耦，避免 defineConfig(test) 触发 tsc -b 类型错误 */
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})
