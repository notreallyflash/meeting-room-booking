/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
// A second checkout can run beside another one: ATRIUM_DEV_PORT and ATRIUM_API_PROXY
// move it to its own port and backend. strictPort makes a busy port an error instead
// of a silent move to the next port, which would still forward to the other backend.
// (Typed here because the project does not depend on @types/node.)
declare const process: { env: Record<string, string | undefined> }
const devPort = Number(process.env.ATRIUM_DEV_PORT ?? 5173)
if (!Number.isInteger(devPort) || devPort < 1 || devPort > 65535) {
  throw new Error(`ATRIUM_DEV_PORT must be a port number, not "${process.env.ATRIUM_DEV_PORT}"`)
}
const apiProxy = process.env.ATRIUM_API_PROXY ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: devPort,
    strictPort: true,
    // Forward API calls to FastAPI so the browser sees a single origin in development.
    proxy: {
      '/api': apiProxy,
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.ts',
  },
})
