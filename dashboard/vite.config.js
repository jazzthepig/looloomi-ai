import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { resolve } from 'path'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': 'http://localhost:8000'
    }
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: {
      input: {
        main: resolve(__dirname, 'index.html'),
        zero: resolve(__dirname, 'zero.html'),
        today: resolve(__dirname, 'today.html'),
        client: resolve(__dirname, 'client.html'),
        vision: resolve(__dirname, 'vision.html'),
        app: resolve(__dirname, 'app.html'),
        quant: resolve(__dirname, 'quant.html'),
        strategy: resolve(__dirname, 'strategy.html'),
        methodology: resolve(__dirname, 'methodology.html'),
        share: resolve(__dirname, 'share.html'),
        portfolio: resolve(__dirname, 'portfolio.html'),
        analytics: resolve(__dirname, 'analytics.html'),
        agent: resolve(__dirname, 'agent.html'),
        // win.html unpublished 2026-10-12 (S-552): hardware / infrastructure internals, stale 84-asset / 30-min claims,
        // 'positioning recommendation' language. Source kept; not built, so not served.
      }
    }
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src')
    }
  }
})
