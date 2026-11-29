import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { readVditorPackage, vditorAssets } from './scripts/vditorAssets.ts'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), vditorAssets()],
  define: { __VDITOR_VERSION__: JSON.stringify(readVditorPackage().version) },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
