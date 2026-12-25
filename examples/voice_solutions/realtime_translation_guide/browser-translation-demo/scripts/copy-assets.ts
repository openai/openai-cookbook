import { copyFileSync, readdirSync } from "node:fs";

const assets = new URL("../src/public/", import.meta.url);
for (const file of readdirSync(assets)) {
  if (/\.(html|css|wav|vtt)$/.test(file)) {
    copyFileSync(new URL(file, assets), new URL(`../dist/${file}`, import.meta.url));
  }
}
