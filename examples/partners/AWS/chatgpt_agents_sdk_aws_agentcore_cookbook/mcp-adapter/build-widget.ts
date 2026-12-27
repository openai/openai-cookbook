import { mkdir, readFile, writeFile } from "node:fs/promises";
import { build } from "vite";

// MCP hosts receive one HTML resource with no server for supporting assets.
const result = await build({
  configFile: false,
  publicDir: false,
  build: {
    lib: { entry: "widget/flight-widget.ts", formats: ["es"] },
    write: false
  }
});

const bundle = Array.isArray(result) ? result[0] : result;
if (!("output" in bundle) || bundle.output.length !== 1) {
  throw new Error("Expected a single widget script");
}
const [script] = bundle.output;
if (script.type !== "chunk" || script.imports.length || script.dynamicImports.length) {
  throw new Error("Widget scripts must be self-contained");
}

const template = await readFile("widget/flight-widget.html", "utf8");
const marker = "/* flight-widget */";
if (!template.includes(marker)) throw new Error("Missing widget script marker");
const html = template.replace(marker, () => script.code.replace(/<\/script/gi, "<\\/script"));
await mkdir("public", { recursive: true });
await writeFile("public/flight-widget.html", html);
