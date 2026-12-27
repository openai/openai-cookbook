import { defineConfig } from "vite";

export default defineConfig({
  publicDir: false,
  build: { license: true },
  server: {
    host: "127.0.0.1",
    cors: false,
    proxy: {
      "/fixtures/audio/": `http://127.0.0.1:${Number(process.env.PLAYER_PORT || 8000)}`
    }
  }
});
