import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

const port = Number(process.env.VIEWER_PORT || 8000);

export default defineConfig({
  plugins: [viteSingleFile()],
  publicDir: false,
  server: {
    host: "127.0.0.1",
    cors: false,
    proxy: { "/api/viewer": `http://127.0.0.1:${port}` }
  },
  build: {
    // Python packages the same document for FastAPI and offline export.
    outDir: "../run_harness/visualization/dist",
    emptyOutDir: true,
    modulePreload: false,
    minify: false
  }
});
