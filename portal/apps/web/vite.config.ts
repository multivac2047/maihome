import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    // The API holds the session cookie; proxying keeps everything same-origin
    // in development so SameSite=Lax behaves as it will in deployment.
    proxy: { '/api': { target: 'http://127.0.0.1:8088', changeOrigin: true } },
  },
})
