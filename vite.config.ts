import { defineConfig } from "vite";

// Only publish these examples and their assets to the local preview server.
const tuning = "audio/audio_understanding_voice_tuning";
const recordings = "audio/sop_voice_workflows/recordings";
const guardrails = "gpt_live_guardrails/recorded-example";
const pages = [
  ["Registration form", "agents_sdk/computer_use_with_daytona/form.html"],
  ["Hindi pronunciation", `${tuning}/recorded-listening-examples/hindi.html`],
  ["Arabic conversations", `${tuning}/recorded-listening-examples/arabic.html`],
  ["Spanish voices", `${tuning}/recorded-spanish-voice-design/comparison.html`],
  ["Voice evaluation", "audio/duplex_voice_agent_evaluation/recorded-example/view-results.html"],
  ["Damaged delivery", `${recordings}/broken-lamp.html`],
  ["Monday interview", `${recordings}/interview-multi-answer.html`],
  ["Tuesday interview", `${recordings}/interview-handoff.html`],
  ["Usage budget explorer", "chatgpt/daily_usage_limits/frontend/index.html"],
  ["Unsafe input", `${guardrails}/example1_demo.html`],
  ["Off-topic requests", `${guardrails}/example2_demo.html`],
  ["Audio quality", `${guardrails}/example3_demo.html`],
  ["Transparent designs", "multimodal/transparent-design-template-demo.html"],
];

export default defineConfig({
  root: "examples",
  publicDir: false,
  html: { additionalAssetSources: { a: { srcAttributes: ["href"], filter: ({ value }) => value.endsWith(".svg") } } },
  appType: "mpa",
  build: {
    outDir: "../dist/preview",
    emptyOutDir: true,
    rolldownOptions: { input: pages.map(([, path]) => "examples/" + path) },
  },
  plugins: [{
    name: "cookbook-index",
    generateBundle() {
      const links = pages.map(([title, path]) => `<li><a href="/${path}">${title}</a></li>`);
      this.emitFile({
        type: "asset",
        fileName: "index.html",
        source: `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cookbook examples</title>
<style>body{font:1.1rem/2 system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem}</style>
<h1>Cookbook examples</h1><ul>${links.join("\n")}</ul></html>`,
      });
    },
  }],
});
