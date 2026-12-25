// Keep published recordings and the Python exporter usable without a Node installation.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

function moduleTag(source: string) {
  const code = readFileSync(join("dist", source.replace(/\.ts$/, ".js")), "utf8");
  if (/<\/script\b/i.test(code)) throw new Error(`Unsafe script terminator in ${source}`);
  return `<script type="module">\n// Generated from ${source} by npm run build.\n${code}</script>`;
}

function embed(path: string, tag: string) {
  const html = readFileSync(path, "utf8");
  const script = /<script type="module"(?: id="audio-comparison-resize")?>[\s\S]*?<\/script>/;
  if (!script.test(html)) throw new Error(`Missing module in ${path}`);
  writeFileSync(path, html.replace(script, () => path.endsWith(".md")
    ? tag.replace('<script type="module">', '<script type="module" id="audio-comparison-resize">')
    : tag));
}

function page(base: string) {
  embed(`${base}.html`, moduleTag(`${base}.ts`));
}

const listening = "examples/audio/audio_understanding_voice_tuning/recorded-listening-examples";
const tabs = moduleTag(`${listening}/listening.ts`);
for (const name of ["hindi", "arabic"]) embed(`${listening}/${name}.html`, tabs);

const duplex = "examples/audio/duplex_voice_agent_evaluation";
const template = `${duplex}/run_harness/visualization/templates/viewer`;
const viewer = moduleTag(`${template}.ts`);
writeFileSync(`${template}.html`, viewer);
embed(`${duplex}/recorded-example/view-results.html`, viewer);

page("examples/agents_api/apps/data_analyst/index");
page("examples/agents_sdk/computer_use_with_daytona/form");
page("examples/audio/audio_understanding_voice_tuning/recorded-spanish-voice-design/comparison");
page("examples/audio/diarization/sample/report");
const recordings = "examples/audio/sop_voice_workflows/recordings";
const playback = moduleTag(`${recordings}/playback.ts`);
for (const name of ["broken-lamp", "interview-handoff"]) embed(`${recordings}/${name}.html`, playback);
page(`${recordings}/interview-multi-answer`);
page("examples/chatgpt/daily_usage_limits/assets/release-explorer");

const guardrails = "examples/gpt_live_guardrails/recorded-example";
page(`${guardrails}/example1_demo`);
const input = moduleTag(`${guardrails}/input-guardrails.ts`);
for (const name of ["example2_demo", "example3_demo"]) embed(`${guardrails}/${name}.html`, input);

page("examples/multimodal/transparent-design-template-demo");
page("examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/mcp-adapter/public/flight-widget");
embed(
  "examples/audio/audio_understanding_voice_tuning_guide.md",
  moduleTag("examples/audio/audio_understanding_voice_tuning/resize.ts"),
);
