import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
  },
  server: {
    port: 3000,
    // Local development against the dashboard BFF (memoryhub-ui/backend).
    proxy: {
      '/api': 'http://localhost:8080',
    },
  },
  build: {
    outDir: 'dist',
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('/node_modules/')) return 'vendor';
          if (/\/src\/pages\/(Knowledge|Documents|Packs|Dreaming|Curation)\.tsx$/.test(id)) return 'pages-knowledge';
          if (id.includes('/src/pages/')) return 'pages';
          return undefined;
        },
      },
    },
  },
});
