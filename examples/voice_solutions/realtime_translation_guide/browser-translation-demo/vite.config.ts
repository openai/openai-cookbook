import { defineConfig } from "vite";
import { handleSessionRequest, loadEnvFiles } from "./src/server.ts";

export default defineConfig({
  root: "src/public",
  publicDir: false,
  appType: "mpa",
  build: {
    outDir: "../../dist",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rolldownOptions: { input: ["src/public/index.html", "src/public/source.html"] },
  },
  plugins: [{
    name: "translation-session",
    configureServer(server) {
      loadEnvFiles();
      server.middlewares.use("/session", (request, response, next) => {
        if (request.method !== "POST" || request.url !== "/") return next();
        handleSessionRequest(request, response, { env: process.env, fetchImpl: fetch }).catch(next);
      });
    },
  }],
});
