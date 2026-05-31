import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Proxies /api requests to the FastAPI backend during development.
// Vitest config is included here so a single config file handles both
// the dev server and the unit test runner.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/diagrams-viewer': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    // jsdom simulates a browser DOM so React components can render in tests
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
    // Exclude Playwright E2E tests — those are run by `npm run test:e2e`
    exclude: ['tests/**', 'node_modules/**'],
  },
})
