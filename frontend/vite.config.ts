import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig, loadEnv } from 'vite'
import type { ProxyOptions } from 'vite'
import { fileURLToPath } from 'url'
import { dirname, resolve } from 'path'

const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const backend = (env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')

  // The provider portal proxies through the dev/preview server so status
  // updates can use PATCH without widening backend CORS.
  const proxy: Record<string, string | ProxyOptions> = {
    '/provider-api': {
      target: backend,
      changeOrigin: true,
      rewrite: (path) => path.replace(/^\/provider-api/, ''),
    },
  }

  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': resolve(__dirname, './src'),
      },
    },
    server: { proxy },
    preview: { proxy },
  }
})
