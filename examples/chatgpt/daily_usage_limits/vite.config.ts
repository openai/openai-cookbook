import { defineConfig } from 'vite';

export default defineConfig({
  root: 'frontend',
  publicDir: false,
  html: { additionalAssetSources: { a: { srcAttributes: ['href'] } } },
  build: { outDir: '../dist', emptyOutDir: true },
});
