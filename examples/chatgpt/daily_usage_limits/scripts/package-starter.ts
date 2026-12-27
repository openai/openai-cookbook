import { hash } from 'node:crypto';
import {
  existsSync, globSync, lstatSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync,
} from 'node:fs';
import { basename, dirname, join, resolve, sep } from 'node:path';
import { parseArgs } from 'node:util';
import { unzipSync, zipSync } from 'fflate';

const root = resolve(import.meta.dirname, '..');
const starter = 'chatgpt-usage-budget-starter';
const download = join(root, 'assets', `${starter}.zip`);

// Only distribution inputs belong here. Never walk private state or installed dependencies.
const patterns = [
  '.gitignore', 'README.md', 'package.json', 'package-lock.json',
  'assets/*.svg', 'assets/release-explorer.html', 'docs/*.md', 'src/*.mjs',
  'release-explorer/index.html', 'release-explorer/*.ts', 'release-explorer/tsconfig.json',
  'release-explorer/package.json', 'release-explorer/package-lock.json',
  'release-explorer/test/*.test.ts', 'test/*.test.mjs', 'aws/*.mjs', 'aws/template.yaml',
  'aws/parameters.example.json', 'aws/package.json', 'aws/package-lock.json',
];
const excluded = new Set(['.private', '.local', 'node_modules', 'dist', '.git']);

function readSource(directory: string, name: string) {
  let path = directory;
  for (const part of name.split('/')) {
    path = join(path, part);
    if (excluded.has(part) || /[\\:]/.test(part) || lstatSync(path).isSymbolicLink()) {
      throw new Error(`Unsafe source path: ${name}`);
    }
  }
  if (!lstatSync(path).isFile()) throw new Error(`Expected a regular file: ${name}`);
  return readFileSync(path);
}

export function sourceFiles(directory = root) {
  const files = new Map<string, Buffer>();
  for (const pattern of patterns) {
    const matches = globSync(pattern, { cwd: directory });
    if (!matches.length) throw new Error(`No source matches required pattern: ${pattern}`);
    for (const relative of matches) {
      const name = relative.split(sep).join('/');
      files.set(name, readSource(directory, name));
    }
  }
  files.set('LICENSE', readSource(resolve(directory, '../../..'), 'LICENSE'));
  return files;
}

export function buildArchive(files: ReadonlyMap<string, Buffer>) {
  const sources = new Map(files);
  const manifest = {
    files: [...files.keys()].sort().map(path => ({ path, sha256: hash('sha256', files.get(path)!) })),
  };
  sources.set('source-manifest.json', Buffer.from(JSON.stringify(manifest, null, 2) + '\n'));
  const entries = Object.fromEntries([...sources.keys()].sort().map(name => [`${starter}/${name}`, sources.get(name)!]));
  // ZIP stores local wall time. Use the same calendar date in every time zone.
  const bytes = zipSync(entries, { level: 9, mtime: new Date(2000, 0, 1), os: 3, attrs: 0o100644 << 16 });
  return { entries, bytes };
}

type Archive = ReturnType<typeof buildArchive>;

function verifyArchive(path: string, expected: Archive) {
  const bytes = existsSync(path) ? readFileSync(path) : null;
  if (!bytes?.equals(expected.bytes)) {
    throw new Error('Starter download is stale. Run npm run package --prefix scripts.');
  }
  const actual = unzipSync(bytes);
  if (Object.keys(actual).length !== Object.keys(expected.entries).length ||
      Object.entries(expected.entries).some(([name, data]) => !actual[name] || !data.equals(actual[name]))) {
    throw new Error('Starter download failed ZIP validation.');
  }
}

// Verify the staged file on the same filesystem before replacing the last good ZIP.
export function publishArchive(path: string, archive: Archive) {
  const staging = mkdtempSync(join(dirname(path), '.starter-'));
  try {
    const candidate = join(staging, basename(path));
    writeFileSync(candidate, archive.bytes);
    verifyArchive(candidate, archive);
    renameSync(candidate, path);
  } finally {
    rmSync(staging, { recursive: true, force: true });
  }
}

export function packageStarter(check: boolean, path = download) {
  const files = sourceFiles();
  const archive = buildArchive(files);
  if (check) verifyArchive(path, archive);
  else publishArchive(path, archive);
  return `${check ? 'Verified' : 'Packaged'} ${files.size} source files + manifest (${archive.bytes.length.toLocaleString('en-US')} bytes).`;
}

if (import.meta.main) {
  const { values } = parseArgs({ options: { check: { type: 'boolean' }, help: { type: 'boolean' } } });
  if (values.help) console.log('Build the starter ZIP, or pass --check to verify it without writing.');
  else console.log(packageStarter(values.check ?? false));
}
