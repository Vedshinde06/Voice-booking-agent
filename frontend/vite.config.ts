import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig, loadEnv } from 'vite'
import type { Plugin, ProxyOptions } from 'vite'
import { fileURLToPath } from 'url'
import { dirname, resolve } from 'path'
import { PRODUCT_NAME, TAGLINE } from './src/brand.ts'

const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)

// Fills the brand placeholders in index.html from src/brand.ts.
function brandHtml(): Plugin {
  return {
    name: 'brand-html',
    transformIndexHtml: (html) =>
      html.replaceAll('%PRODUCT_NAME%', PRODUCT_NAME).replaceAll('%TAGLINE%', TAGLINE),
  }
}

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
    plugins: [react(), tailwindcss(), brandHtml()],
    resolve: {
      alias: {
        '@': resolve(__dirname, './src'),
      },
    },
    server: { proxy },
    preview: { proxy },
  }
})
