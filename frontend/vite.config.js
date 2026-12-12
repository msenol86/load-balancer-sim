import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Forward /api/... to the FastAPI dev server, so the browser only talks to this origin (no CORS needed).
    // In Docker, nginx does the same job.
    // API_PROXY_TARGET points it at a backend on another address (default: the local uvicorn on port 8000).
    proxy: {
      '/api': process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8000',
    },
  },
})
