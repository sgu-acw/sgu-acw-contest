import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  base: './',
  build: { target: 'chrome108' },
  plugins: [vue()],
  server: {
    port: 5173,
  },
})
