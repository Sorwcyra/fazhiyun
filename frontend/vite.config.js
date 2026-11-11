import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

// 后端地址可通过 VITE_API_TARGET 覆盖（默认 http://localhost:8000）。
// 本机 8000 落在 Windows 排除端口区间时，在 frontend/.env.local 中改为实际端口。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_API_TARGET || process.env.VITE_API_TARGET || 'http://localhost:8000'

  return {
    plugins: [vue(), tailwindcss()],
    server: {
      port: Number(env.VITE_DEV_PORT || 5173),
      proxy: {
        '/api': {
          target,
          changeOrigin: true,
        },
      },
    },
  }
})
