import { defineConfig } from "vite";

export default defineConfig({
  root: "src/public",
  publicDir: false,
  envDir: false,
  build: {
    outDir: "../../dist",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    rolldownOptions: {
      input: {
        app: "src/public/index.html",
        source: "src/public/source.html",
        "pcm16-capture.worklet": "src/public/pcm16-capture.worklet.ts",
      },
      // Keep the recording, captions and worklet at their original URLs.
      output: { entryFileNames: "[name].js", assetFileNames: "[name][extname]" },
    },
  },
});
