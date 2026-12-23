import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const backend = 'http://127.0.0.1:5000';

export default defineConfig({
  plugins: [react()],
  base: '/arena-assets/',
  server: {
    proxy: {
      '/api': backend,
      '/auth': backend,
      '/logout': backend,
      '/container': backend,
      '/hints': backend,
      '/files': backend,
      '/uploads': backend,
      '/avatars': backend,
      '/admin': backend,
      '/about': backend,
      '/vdp': backend,
      '/static': backend,
      '^/labs/(api/|\\d+/(api|submit|explore))': backend,
      '/scoreboard/api': backend,
      '/socket.io': { target: backend, ws: true },
    },
  },
})
