import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { getListenHost, handleSessionRequest, loadEnvFiles } from "./src/server.ts";

const root = resolve(import.meta.dirname, "src/public");

export default defineConfig(({ command }) => {
  if (command === "serve") loadEnvFiles();
  return {
    root,
    publicDir: false,
    envDir: false,
    appType: "mpa",
    plugins: [
      react(),
      {
        name: "translation-session",
        apply: "serve",
        configureServer(server) {
          server.middlewares.use("/session", (request, response, next) => {
            if (request.method !== "POST" || request.url !== "/") return next();
            handleSessionRequest(request, response).catch(next);
          });
        },
      },
    ],
    server: {
      host: getListenHost(),
      port: Number(process.env.PORT ?? 5173),
      cors: false,
      fs: { allow: [root, resolve(import.meta.dirname, "node_modules")] },
    },
    build: {
      outDir: "../../dist",
      emptyOutDir: true,
      assetsInlineLimit: 0,
      rolldownOptions: {
        input: {
          app: resolve(root, "index.html"),
          source: resolve(root, "source.html"),
          "pcm16-capture.worklet": resolve(root, "pcm16-capture.worklet.ts"),
        },
        // Keep the recording, captions and worklet at their original URLs.
        output: { entryFileNames: "[name].js", assetFileNames: "[name][extname]" },
      },
    },
  };
});
