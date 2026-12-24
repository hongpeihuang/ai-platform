import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

/**
 * 前端构建配置。
 * - 开发环境：/api 代理到本地 FastAPI（默认 8000 端口）。
 * - 生产环境：构建产物由 FastAPI 直接托管，因此无需另外部署 Nginx 即可运行。
 * 代理目标可通过环境变量 VITE_PROXY_TARGET 覆盖，便于前后端分离调试。
 */
export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/api': {
        target: process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 900,
  },
})
