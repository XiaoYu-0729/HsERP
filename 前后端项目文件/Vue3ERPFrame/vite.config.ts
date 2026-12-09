import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

// 开发期用代理把 /api 转发到 Django，前后端同源：
// 好处是 Cookie（refresh_token）不需要 SameSite=None，也不会触发跨域预检。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd())
  const target = env.VITE_API_PROXY || 'http://127.0.0.1:8000'

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      host: '127.0.0.1',
      port: 5173,
      proxy: {
        '/api': {
          target,
          changeOrigin: true,
        },
        '/media': {
          target,
          changeOrigin: true,
        },
        // 报表中心：积木报表的页面与接口（iframe 里直接请求，必须同源，
        // 端口的 Cookie 才能带上；由 Django 反代到 Spring Boot :8080）
        '/jmreport': {
          target,
          changeOrigin: true,
        },
      },
    },
    build: {
      outDir: 'dist',
      chunkSizeWarningLimit: 1200,
      rollupOptions: {
        output: {
          manualChunks: {
            vue: ['vue', 'vue-router', 'pinia'],
            element: ['element-plus', '@element-plus/icons-vue'],
          },
        },
      },
    },
  }
})
