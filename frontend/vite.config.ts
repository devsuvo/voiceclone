import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: http://localhost:5173 with /api proxied to the FastAPI backend.
// Build: frontend/dist, served by FastAPI at http://127.0.0.1:8070
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8070' } },
  build: { outDir: 'dist', emptyOutDir: true },
})
