import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  devtools: {
    // Remove this `apply` property to enable devtools for build as well
    apply: 'serve',
  },
  plugins: [react(), tailwindcss()],
  // `npm run dev` serves the page; the API runs on 8010, or wherever API=http://... says.
  server: { proxy: { '/api': process.env.API ?? 'http://localhost:8010' } },
})
