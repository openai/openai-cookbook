# Verify the usage budget starter

Run these commands from `examples/chatgpt/daily_usage_limits` in the repository. The packaging checks use Python 3.11 or later and the standard library. The local simulations need Node.js 24 or later. They use fictional accounts and require no Admin API key or npm install.

```sh
python3 scripts/test_package_starter.py
python3 scripts/package_starter.py --check
node --test test/*.test.ts
node src/demo.ts --unit credit
node src/demo.ts --unit usd
```

Both demos should finish with `Demo complete. All simulated state stayed in memory.` The packaging tests build in a temporary directory. They check the file hashes, reject stale downloads, and verify that a failed build leaves the previous ZIP intact.

Edit the explorer in `frontend/`. From the starter directory, run `npm ci --ignore-scripts` and `npm start` to test the Vite build, or `npm run dev` for live edits. The ZIP includes the frontend source and its lockfile. The generated `dist/` stays local.

After editing a file included in the starter, rebuild the ZIP once with `python3 scripts/package_starter.py`. Run `--check` again and include the rebuilt ZIP with the source changes. The packaging scripts themselves stay outside the download.

To check the TypeScript sources, install both sets of dependencies and run the compiler from the same directory.

```bash
npm ci --ignore-scripts
npm ci --prefix aws --ignore-scripts
npm run typecheck
```

For the full release check, [verify the extracted starter](../docs/verification.md#verify-the-starter-download).
