import { defineConfig } from 'orval';

/**
 * types-only：只提交 models；client 产物进 gitignore，手写 apiRequest 仍是唯一 fetcher。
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
