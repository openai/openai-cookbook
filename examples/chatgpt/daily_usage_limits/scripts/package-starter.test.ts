import assert from 'node:assert/strict';
import { hash } from 'node:crypto';
import {
  mkdtempSync, readFileSync, readdirSync, rmSync, statSync, symlinkSync, utimesSync, writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test, type TestContext } from 'node:test';
import { unzipSync } from 'fflate';
import { buildArchive, packageStarter, publishArchive, sourceFiles } from './package-starter.ts';

function temporaryDirectory(t: TestContext) {
  const directory = mkdtempSync(join(tmpdir(), 'usage starter '));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  return directory;
}

test('the ZIP contains the allowed sources, license and a sorted manifest of their exact bytes', t => {
  const path = join(temporaryDirectory(t), 'starter.zip');
  packageStarter(false, path);
  const prefix = 'chatgpt-usage-budget-starter/';
  const entries = unzipSync(readFileSync(path), {
    filter({ mtime, attrs, compression }) {
      assert.deepEqual(mtime, new Date(2000, 0, 1));
      assert.equal(attrs >>> 16, 0o100644);
      assert.equal(compression, 8);
      return true;
    },
  });
  const files = sourceFiles();
  const names = [...files.keys()].sort();
  for (const name of ['.gitignore', 'LICENSE', 'assets/release-explorer.html', 'release-explorer/main.ts']) {
    assert.ok(files.has(name), name);
  }
  assert.ok(names.every(name => !/(^|\/)(scripts|node_modules|dist|\.private|\.local|\.git)\/|\\|\.zip$/.test(name)));
  assert.deepEqual(Object.keys(entries), [...names, 'source-manifest.json'].sort().map(name => prefix + name));
  const manifest = JSON.parse(Buffer.from(entries[prefix + 'source-manifest.json']).toString());
  assert.deepEqual(manifest.files, names.map(path => {
    const content = entries[prefix + path];
    assert.ok(files.get(path)!.equals(content), path);
    return { path, sha256: hash('sha256', content) };
  }));
});

test('checking a current, stale or missing ZIP never writes it', t => {
  const directory = temporaryDirectory(t);
  const path = join(directory, 'starter.zip');
  assert.throws(() => packageStarter(true, path), /stale/);
  assert.deepEqual(readdirSync(directory), []);
  packageStarter(false, path);
  utimesSync(path, 1, 1);
  const before = statSync(path).mtimeMs;
  packageStarter(true, path);
  assert.equal(statSync(path).mtimeMs, before);
  writeFileSync(path, 'outdated');
  assert.throws(() => packageStarter(true, path), /stale/);
  assert.equal(readFileSync(path, 'utf8'), 'outdated');
});

test('a failed replacement preserves the previous ZIP and cleans up staging', t => {
  const directory = temporaryDirectory(t);
  const path = join(directory, 'starter.zip');
  const original = buildArchive(new Map([['README.md', Buffer.from('last good copy')]]));
  publishArchive(path, original);
  assert.throws(() => publishArchive(path, { ...original, bytes: Buffer.from('truncated') }), /zip/i);
  const wrong = buildArchive(new Map([['README.md', Buffer.from('different')]]));
  assert.throws(() => publishArchive(path, { ...original, bytes: wrong.bytes }), /ZIP validation/);
  assert.ok(readFileSync(path).equals(original.bytes));
  assert.deepEqual(readdirSync(directory), ['starter.zip']);
});

test('input order and time zone do not affect the ZIP bytes', t => {
  const files = new Map([['src/demo.mjs', Buffer.from('// demo')], ['README.md', Buffer.from('guide')]]);
  const previous = process.env.TZ;
  t.after(() => {
    if (previous === undefined) delete process.env.TZ;
    else process.env.TZ = previous;
  });
  process.env.TZ = 'America/Los_Angeles';
  const first = buildArchive(files);
  process.env.TZ = 'Pacific/Kiritimati';
  assert.deepEqual(buildArchive(new Map([...files].reverse())).bytes, first.bytes);
});

test('missing required sources and symbolic links cannot enter the archive', t => {
  const directory = temporaryDirectory(t);
  assert.throws(() => sourceFiles(directory), /No source matches required pattern/);
  const target = join(directory, 'private.txt');
  writeFileSync(target, 'fixture');
  try {
    symlinkSync(target, join(directory, '.gitignore'));
  } catch (error) {
    if (process.platform === 'win32' && (error as NodeJS.ErrnoException).code === 'EPERM') {
      return t.skip('Creating symbolic links requires privileges on this Windows host');
    }
    throw error;
  }
  assert.throws(() => sourceFiles(directory), /Unsafe source path/);
});
