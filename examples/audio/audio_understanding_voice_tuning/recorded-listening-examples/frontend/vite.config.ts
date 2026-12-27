import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  appType: "mpa",
  publicDir: false,
  build: { license: true },
  server: { host: "127.0.0.1", cors: false }
});
