import { defineConfig } from 'vite';

export default defineConfig({
  envDir: false,
  publicDir: false,
  build: {
    // FastAPI serves only the built HTML and this module.
    rolldownOptions: { output: { entryFileNames: 'app.js' } },
  },
});
