import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    proxy: {
      '/api': process.env.APIWATCH_API_ORIGIN ?? (mode === 'demo' ? 'http://127.0.0.1:8001' : 'http://127.0.0.1:8000'),
    },
  },
}))
