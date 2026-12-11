import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// `npm run dev` here serves the lab with hot reload on 5174 and sends /api to the API on 5173.
export default defineConfig({
  plugins: [react()],
  server: { port: 5174, proxy: { '/api': 'http://localhost:5173' } },
});
