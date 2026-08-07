import { defineConfig } from 'orval';

/**
 * types-only：只提交 models；client 产物（endpoints.ts）进 gitignore，手写 apiRequest 仍是唯一 fetcher。
 *
 * 注意：orval 8 强制需要 target 且 client 不接受 false/null（实测报错），
 * 无法配置关闭 client 生成；endpoints.ts 为不入库、无引用的本地产物，
 * 契约校验以 `check:api`（git diff models）为准，禁止 import endpoints.ts。
 */
export default defineConfig({
  biddingApi: {
    input: '../contracts/openapi.json',
    output: {
      mode: 'single',
      target: './src/api/generated/client/endpoints.ts',
      schemas: './src/api/generated/models',
      client: 'fetch',
      clean: true,
      indexFiles: true,
    },
  },
});
