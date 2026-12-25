import { defineConfig } from "vite";

export default defineConfig({
  server: {
    // Keep the browser's Host and Origin paired for FastAPI's same-origin check.
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
