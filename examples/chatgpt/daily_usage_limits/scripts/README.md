# Verify the usage budget starter

Run these commands with Node.js 26 from `examples/chatgpt/daily_usage_limits` in the repository. The packaging tools and their dependencies stay outside the download.

```sh
npm ci --prefix scripts
npm run verify --prefix scripts
```

The `verify` command type-checks the TypeScript code, runs the packaging tests, and checks the existing ZIP without writing to it. The tests verify file hashes, reproducible builds across time zones, and recovery from a failed replacement.

If you changed the calculator, [build and verify the offline HTML](../docs/verification.md#verify-the-browser-calculator) before packaging. After editing any included file, run `npm run package --prefix scripts`, then `npm run verify --prefix scripts`. Include the rebuilt ZIP with the source changes.

## Run the local simulations

The controller tests and demos use fictional accounts and need Node.js 24 or later. They require no Admin API key or npm install.

```sh
node --test test/*.test.mjs
node src/demo.mjs --unit credit
node src/demo.mjs --unit usd
```

Both demos should finish with `Demo complete. All simulated state stayed in memory.` For the full release check, [verify the extracted starter](../docs/verification.md#verify-the-starter-download).
