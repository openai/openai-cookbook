import { execFile } from 'node:child_process';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { existsSync, mkdtempSync, readFileSync, renameSync, rmSync } from 'node:fs';
import { createServer, request } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { DatabaseSync } from 'node:sqlite';
import { test, type TestContext } from 'node:test';
import { pathToFileURL } from 'node:url';
import { promisify } from 'node:util';
import OpenAI from 'openai';
import { Client } from 'pg';
import { build, createServer as createViteServer, preview } from 'vite';
import { DataAnalyst } from './agent.ts';
import { MemoryStore } from './memory.ts';
import { analystConfig } from './vite.config.ts';
import { Warehouse } from './warehouse.ts';

function folder(t: TestContext) {
  const path = mkdtempSync(join(tmpdir(), 'analyst-test-'));
  t.after(() => rmSync(path, { recursive: true, force: true }));
  return path;
}

type Call = { name: string; args: object };
type Turn = { text: string; calls?: Call[]; failed?: boolean; disconnect?: boolean };

// Exercise the SDK's actual stream collection, function dispatch and tool-result submission.
function events({ text, calls = [], failed }: Turn) {
  const session = { id: 'session', status: 'idle' };
  const turn = { id: 'turn', session_id: session.id, subagent_id: null };
  const data = [
    { type: 'agent.session.created', session },
    { type: 'agent.session.turn.created', turn },
    ...calls.map(({ name, args }, i) => ({
      type: 'agent.session.turn.item.added',
      item: { type: 'function_call', turn_id: turn.id, call_id: String(i), name, arguments: args },
    })),
    {
      type: 'agent.session.turn.item.done', output_index: 0,
      item: {
        type: 'message', id: 'message', status: 'completed', turn_id: turn.id,
        content: [{ type: 'output_text', text }],
      },
    },
    failed
      ? { type: 'agent.session.turn.failed', turn: { ...turn, status: 'failed' } }
      : { type: 'agent.session.turn.completed', turn: { ...turn, status: 'completed' } },
    { type: 'agent.session.idle', session },
  ];
  return data.map((event, i) =>
    'data: ' + JSON.stringify({ event_id: String(i), turn_id: turn.id, ...event }) + '\n\n'
  ).join('');
}

function fixture(t: TestContext, ...turns: Turn[]) {
  const demoDirectory = folder(t);
  const warehouse = new Warehouse({ demoDirectory });
  const deleted: string[] = [];
  const mock = { failDelete: false };
  const outputs: { success: boolean; output?: string }[] = [];
  const created: Record<string, unknown>[] = [];
  const client = new OpenAI({
    apiKey: 'offline', maxRetries: 0, baseURL: 'http://127.0.0.1:1',
    fetch: async (input, init) => {
      const path = new URL(String(input)).pathname;
      const body = JSON.parse(String(init?.body ?? '{}'));
      if (init?.method === 'DELETE') {
        deleted.push(path);
        if (mock.failDelete) return Response.json({ error: { message: 'private detail' } }, { status: 400 });
        return Response.json({});
      }
      if (path === '/agents/sessions/session') return Response.json({ id: 'session', status: 'idle' });
      if (path === '/agents/sessions/session/events' && init?.method === 'POST') {
        const [event] = body.events;
        if (event.type === 'agent.session.input.tool_result') outputs.push(event);
        return new Response(null, { status: 202 });
      }
      if (path === '/agents/sessions') created.push(body);
      else assert.equal(path, '/agents/sessions/session/events');
      const next = turns.shift();
      if (!next) return Response.json({ error: { message: 'private provider detail' } }, { status: 400 });
      const stream = next.disconnect ? new ReadableStream({
        start(controller) {
          const [created] = events(next).split('\n\n');
          controller.enqueue(Buffer.from(created + '\n\n'));
        },
        pull(controller) { controller.error(new Error('Connection lost')); },
      }) : events(next);
      return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } });
    },
  });
  const analyst = new DataAnalyst(client, warehouse);
  t.after(() => analyst.close());
  return { analyst, warehouse, deleted, outputs, created, mock, demoDirectory };
}

test('two turns execute independent SQL on one session and reject overlapping or foreign follow-ups', async t => {
  const count = 'SELECT COUNT(*) AS n FROM signups WHERE paid = 1';
  const enterprise = count + " AND segment = 'enterprise'";
  const query = (sql: string) => ({ name: 'query_warehouse', args: { sql } });
  const { analyst, outputs, created, deleted } = fixture(t,
    { text: 'Five.', calls: [query(count)] },
    { text: 'Three.', calls: [query(enterprise)] },
  );
  await assert.rejects(analyst.answer('  '), /Enter a question/);
  await assert.rejects(analyst.answer('Unknown', 'unknown'), /Start a new/);
  const first = await analyst.answer('Count paid signups.');
  const id = first.conversation_id;
  await assert.rejects(analyst.answer('Check again.', id, 'bob'), /Start a new/);
  const followUp = analyst.answer('Only enterprise.', id);
  await assert.rejects(analyst.answer('Overlap', id), /Wait/);
  const second = await followUp;
  assert.equal(second.conversation_id, id);
  assert.deepEqual([first.answer, second.answer], ['Five.', 'Three.']);
  assert.deepEqual([first.queries, second.queries], [[count], [enterprise]]);
  assert.deepEqual(outputs.map(o => JSON.parse(o.output!).rows), [[{ n: 5 }], [{ n: 3 }]]);
  assert.deepEqual(outputs.map(o => JSON.parse(o.output!).truncated), [false, false]);
  assert.equal(created.length, 1);
  assert.deepEqual(created[0].environment, { type: 'none' });
  assert.equal(created[0].input, 'Count paid signups.');
  assert.equal(created[0].stream, true);
  assert.ok(!('toolHandlers' in created[0]));
  await analyst.close();
  assert.deepEqual(deleted, ['/agents/sessions/session']);
});

test('a tool cannot choose a note, share it or save it twice', async t => {
  const save = { name: 'save_memory', args: { note: 'untrusted', scope: 'team' } };
  const { analyst, warehouse, outputs } = fixture(t,
    { text: 'No.', calls: [save] }, { text: 'Saved.', calls: [save, save] },
  );
  const first = await analyst.answer('Count signups.', undefined, 'alice');
  assert.equal(outputs[0].success, false);
  assert.ok(!existsSync(warehouse.memory.path));
  const result = await analyst.answer('Remember: Check dates.', first.conversation_id, 'alice');
  assert.deepEqual(result.memories.map(m => [m.note, m.scope]), [['Check dates.', 'personal']]);
  assert.equal(outputs[1].output, outputs[2].output);
  assert.deepEqual(warehouse.memory.list('bob'), []);
  assert.equal(warehouse.memory.delete(result.memories[0].id, 'bob'), false);
});

for (const turn of [{ text: 'partial', failed: true }, { text: '   ' }]) {
  test(`failed or empty first turn is cleaned up (${turn.failed ? 'failed' : 'empty'})`, async t => {
    const { analyst, deleted } = fixture(t, turn);
    await assert.rejects(analyst.answer('Count signups.'));
    await analyst.close();
    assert.deepEqual(deleted, ['/agents/sessions/session']);
  });
}

test('a disconnect immediately after session creation still allows cleanup', async t => {
  const { analyst, deleted } = fixture(t, { text: '', disconnect: true });
  await assert.rejects(analyst.answer('Count signups.'), /Connection lost/);
  await analyst.close();
  assert.deepEqual(deleted, ['/agents/sessions/session']);
});

test('failed follow-ups release the conversation and cleanup does not leak provider errors', async t => {
  const { analyst, mock } = fixture(t, { text: 'First' }, { text: 'Partial', failed: true }, { text: 'Recovered' });
  const first = await analyst.answer('Count signups.');
  await assert.rejects(analyst.answer('Retry', first.conversation_id));
  const next = await analyst.answer('Retry', first.conversation_id);
  assert.equal(next.answer, 'Recovered');
  mock.failDelete = true;
  await assert.rejects(analyst.close(), error => {
    assert.match(String(error), /cleanup/);
    assert.doesNotMatch(String(error), /private detail/);
    return true;
  });
});

test('demo ignores local settings, exposes the schema and bounds read-only queries', async t => {
  const warehouse = new Warehouse({
    demoDirectory: folder(t), url: 'invalid://ignore', context: {}, memoryPath: '/ignore',
  });
  assert.deepEqual(await warehouse.summary(), { engine: 'SQLite', tables: 1, metrics: 1, documents: 0, memories: 0 });
  const { tables } = await warehouse.searchTables('signups');
  assert.deepEqual(tables[0].columns.map(c => c.name), ['segment', 'channel', 'paid']);
  assert.equal(warehouse.searchContext('paid').metrics.length, 1);
  for (const sql of ['UPDATE signups SET paid = 0', 'SELECT 1; SELECT 2', 'WITH x AS (SELECT 1) DELETE FROM signups']) {
    await assert.rejects(warehouse.query(sql));
  }
  await assert.rejects(warehouse.query('SELECT zeroblob(1048576)'));
  const recursive = 'WITH RECURSIVE n(x) AS (VALUES (1) UNION ALL SELECT x+1 FROM n WHERE x < 1000000000)';
  assert.equal((await warehouse.query(recursive + ' SELECT * FROM n')).row_count, 100);
  await assert.rejects(warehouse.query(recursive + ' SELECT COUNT(*) FROM n'), /timed out/);
  assert.equal((await warehouse.query('SELECT * FROM signups;')).row_count, 8);
});

test('only rows omitted by the tool count as truncated, after SQL limits and offsets', async t => {
  const path = join(folder(t), 'items.db');
  const db = new DatabaseSync(path);
  db.exec(`CREATE TABLE items(id INTEGER PRIMARY KEY);
           WITH RECURSIVE ids(id) AS (VALUES (0) UNION ALL SELECT id+1 FROM ids WHERE id < 100)
           INSERT INTO items SELECT id FROM ids;`);
  db.close();
  const warehouse = new Warehouse({ url: pathToFileURL(path).href.replace(/^file:/, 'sqlite:'), context: {} });
  for (const [suffix, count, offset, truncated] of [
    [' LIMIT 0', 0, 0, false],
    [' LIMIT 99', 99, 0, false],
    [' LIMIT 100', 100, 0, false],
    [' LIMIT 101 OFFSET 1', 100, 1, false],
    [' LIMIT 101', 100, 0, true],
    ['', 100, 0, true],
  ] as const) {
    const sql = 'SELECT id FROM items ORDER BY id' + suffix;
    const rows = Array.from({ length: count }, (_, i) => ({ id: i + offset }));
    assert.deepEqual(await warehouse.query(sql), { sql, rows, row_count: count, truncated });
  }
  // An error evaluating the lookahead row must not become a successful partial answer.
  await assert.rejects(warehouse.query(
    'SELECT CASE WHEN id = 100 THEN abs(-9223372036854775808) ELSE id END FROM items ORDER BY id',
  ));
});

test('SQLite opens only the requested file, read-only, without creating missing files', async t => {
  const dir = folder(t);
  for (const name of ['café 2026.db', 'sales#2026.db', 'sales%232026.db', ...(process.platform === 'win32' ? [] : ['sales?2026.db'])]) {
    const path = join(dir, name);
    const url = pathToFileURL(path).href.replace(/^file:/, 'sqlite:');
    const db = new DatabaseSync(path);
    db.exec('CREATE TABLE marker(label TEXT)');
    db.prepare('INSERT INTO marker VALUES (?)').run(name);
    db.close();
    const w = new Warehouse({ url, context: {} });
    assert.deepEqual((await w.query('SELECT * FROM marker')).rows, [{ label: name }]);
    await assert.rejects(w.query('WITH x AS (SELECT 1) DELETE FROM marker'));
    await assert.rejects(new Warehouse({ url: url + '.missing', context: {} }).tableNames());
    assert.ok(!existsSync(path + '.missing'));
  }
});

test('SQLite sends large integers losslessly and keeps safe integers numeric', async t => {
  const path = join(folder(t), 'orders.db');
  const db = new DatabaseSync(path);
  db.exec(`CREATE TABLE orders(id INTEGER, quantity INTEGER);
           INSERT INTO orders VALUES (9007199254740993, 5), (-9223372036854775808, 9007199254740991);`);
  db.close();
  const warehouse = new Warehouse({ url: pathToFileURL(path).href.replace(/^file:/, 'sqlite:'), context: {} });
  assert.deepEqual((await warehouse.query('SELECT * FROM orders ORDER BY id DESC')).rows, [
    { id: '9007199254740993', quantity: 5 },
    { id: '-9223372036854775808', quantity: Number.MAX_SAFE_INTEGER },
  ]);
});

test('SQLite preserves non-UTF-8 filenames', { skip: process.platform !== 'linux' }, async t => {
  const path = join(folder(t), 'sales');
  const db = new DatabaseSync(path);
  db.exec('CREATE TABLE marker(label TEXT)');
  db.close();
  renameSync(path, Buffer.concat([Buffer.from(path), Buffer.of(255)]));
  const warehouse = new Warehouse({ url: 'sqlite:' + path + '%FF', context: {} });
  assert.deepEqual(await warehouse.tableNames(), ['marker']);
});

test('memory search matches note text only and keeps saved order', t => {
  const store = new MemoryStore(join(folder(t), 'notes.json'));
  for (let i = 0; i < 10; i++) store.save(`Region ${i}\nreports local currency.`, 'team');
  store.save('Monthly active user counts exclude internal accounts.', 'team');
  store.save('Net revenue excludes taxes.');
  assert.deepEqual(store.search('monthly active user').map(m => m.note), ['Monthly active user counts exclude internal accounts.']);
  assert.deepEqual(store.search('team churn'), []);
  assert.deepEqual(store.search('net revenue').map(m => m.note), ['Net revenue excludes taxes.']);
  assert.deepEqual(store.search(''), store.list().slice(0, 10));
  assert.deepEqual(store.search('region'), store.list().slice(0, 10));
});

test('PostgreSQL uses read-only transactions, a timeout and a bounded cursor', async t => {
  const statements: string[] = [];
  const rows = Array.from({ length: 101 }, (_, id) => ({ id }));
  t.mock.method(Client.prototype, 'connect', async () => {});
  const end = t.mock.method(Client.prototype, 'end', async () => {});
  t.mock.method(Client.prototype, 'query', async (sql: string, params: string[]) => {
    statements.push(sql);
    if (sql.includes('information_schema.tables')) return { rows: [{ name: 'finance.orders' }, { name: 'sales.orders' }] };
    if (sql.includes('information_schema.columns')) {
      assert.deepEqual(params, ['finance', 'orders']);
      return { rows: [{ name: 'id', type: 'integer', nullable: false }] };
    }
    return { rows: sql.startsWith('FETCH') ? rows : [] };
  });
  const context = { tables: [{ name: 'orders', owner: 'Shared' }, { name: 'finance.orders', owner: 'Treasury' }] };
  const warehouse = new Warehouse({ url: 'postgresql://localhost/sample', context });
  assert.deepEqual((await warehouse.searchTables('Treasury')).tables, [{
    name: 'finance.orders', owner: 'Treasury', columns: [{ name: 'id', type: 'integer', nullable: false }],
  }]);
  assert.deepEqual(warehouse.tableContext('sales.orders'), { name: 'sales.orders', owner: 'Shared' });
  const sql = 'SELECT id FROM finance.orders ORDER BY id';
  assert.deepEqual(await warehouse.query(sql), { sql, rows: rows.slice(0, 100), row_count: 100, truncated: true });
  assert.deepEqual(statements.slice(-4), [
    'BEGIN READ ONLY', "SET LOCAL statement_timeout = '30s'",
    `DECLARE results NO SCROLL CURSOR FOR ${sql}`, 'FETCH FORWARD 101 FROM results',
  ]);
  assert.equal(end.mock.callCount(), 3);
  const other = new Warehouse({ url: 'sqlite:///unused.db', context: { tables: [context.tables[1]] } });
  assert.deepEqual(other.tableContext('orders'), { name: 'orders' });
  assert.deepEqual(other.tableContext('sales.orders'), { name: 'sales.orders' });
});

async function listen(t: TestContext, server: ReturnType<typeof createServer>) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => server.close());
  const address = server.address();
  assert.ok(address && typeof address !== 'string');
  return 'http://127.0.0.1:' + address.port;
}

function webConfig(analyst: DataAnalyst) {
  const config = analystConfig(() => ({ analyst, warehouse: analyst.warehouse, close: () => analyst.close() }));
  return {
    ...config, configFile: false, logLevel: 'silent',
    server: { ...config.server, port: 0 },
    preview: { ...config.preview, port: 0 },
  } as const;
}

async function devServer(t: TestContext, analyst: DataAnalyst) {
  const server = await createViteServer(webConfig(analyst));
  t.after(() => server.close());
  await server.listen();
  return server.resolvedUrls!.local[0].slice(0, -1);
}

test('default startup serves all three examples without a key or warehouse', { timeout: 20_000 }, async t => {
  const portProbe = createServer();
  const url = await listen(t, portProbe);
  await new Promise<void>(resolve => portProbe.close(() => resolve()));
  const child = execFile(process.execPath, ['main.ts', '--port', new URL(url).port], {
    cwd: import.meta.dirname, env: { TMPDIR: folder(t), WAREHOUSE_URL: 'invalid://ignore' },
  });
  const exited = once(child, 'exit');
  t.after(async () => {
    child.kill('SIGINT');
    await exited;
  });
  const lines = createInterface({ input: child.stdout! });
  for await (const line of lines) {
    if (line.includes(url)) break;
  }
  assert.equal(child.exitCode, null);
  assert.equal((await (await fetch(url + '/api/warehouse')).json()).offline, true);
  const html = await (await fetch(url)).text();
  const questions = [...html.matchAll(/<button class="idea"[^>]*>([^<]+)<\/button>/g)];
  const ask = async (question: string) => {
    const response = await fetch(url + '/api/ask', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question }),
    });
    assert.equal(response.status, 200);
    return response.json();
  };
  const answers = [];
  for (const [, question] of questions) {
    const result = await ask(question.trim());
    assert.match(result.queries[0], /^SELECT /);
    answers.push(result.answer);
  }
  assert.deepEqual(answers, ['Paid signups: 5', 'mobile: 2\nweb: 3', 'Paid signups: 3']);
  assert.deepEqual((await ask('SELECT * FROM signups')).queries, []);
  assert.equal((await ask('Remember: Count paid signups.')).memories[0].scope, 'personal');
});

test('CLI questions require a key and web startup requires a loopback address', async t => {
  await assert.rejects(promisify(execFile)(process.execPath, ['main.ts', '--demo', '--prompt', 'Count.'], {
    cwd: import.meta.dirname, env: {}, timeout: 10_000,
  }), /Set OPENAI_API_KEY/);
  const { analyst } = fixture(t);
  const config = webConfig(analyst);
  await assert.rejects(createViteServer({
    ...config, server: { ...config.server, host: '0.0.0.0' },
  }), /127\.0\.0\.1/);
});

test('Vite serves the UI and same-origin API without exposing server files', async t => {
  const { analyst } = fixture(t);
  const url = await devServer(t, analyst);
  const html = await (await fetch(url)).text();
  assert.match(html, /\/@vite\/client/);
  assert.match(html, /browser\.ts/);
  assert.equal((await fetch(url + '/api/warehouse')).status, 200);
  for (const path of ['/.env', '/memories.json', '/main.ts', '/agent.ts', '/vite.config.ts',
    '/@fs/' + join(import.meta.dirname, 'server.ts') + '?raw']) {
    assert.ok([403, 404].includes((await fetch(url + path)).status), path);
  }
});

test('Vite preview uses the built assets and same API and reports a missing build', async t => {
  const { analyst } = fixture(t);
  const config = { ...webConfig(analyst), build: { outDir: folder(t) } };
  await assert.rejects(preview(config), /npm run build/);
  await build(config);
  const server = await preview(config);
  t.after(() => server.close());
  const url = server.resolvedUrls!.local[0];
  const html = await (await fetch(url)).text();
  assert.doesNotMatch(html, /@vite|browser\.ts/);
  const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)];
  assert.equal(assets.length, 2);
  for (const [, asset] of assets) {
    const response = await fetch(new URL(asset, url));
    assert.equal(response.status, 200);
    assert.doesNotMatch(await response.text(), /OPENAI_API_KEY|WAREHOUSE_URL|node:sqlite/);
  }
  assert.equal((await fetch(url + 'api/warehouse')).status, 200);
  assert.equal((await fetch(url + 'browser.ts')).status, 404);
});

test('reject foreign hosts, origins and invalid bodies without leaking provider errors', async t => {
  const { analyst, created } = fixture(t, { text: 'Five.' });
  const url = await devServer(t, analyst);
  const ask = (origin: string, question: unknown = 'Count signups.') => fetch(url + '/api/ask', {
    method: 'POST', headers: { origin, 'Content-Type': 'application/json' }, body: JSON.stringify({ question }),
  });
  for (const origin of ['null', 'https://example.org', 'http://localhost:8000']) {
    assert.equal((await ask(origin)).status, 403);
  }
  const req = request(url, { headers: { Host: 'example.org' } });
  req.end();
  const [response] = await once(req, 'response');
  assert.equal(response.statusCode, 403);
  response.resume();
  assert.equal((await ask(url, '')).status, 400);
  assert.equal((await ask(url, 123)).status, 422);
  assert.equal(created.length, 0);
  assert.match(await (await ask(url)).text(), /Five/);
  const failure = await ask(url);
  assert.equal(failure.status, 502);
  assert.doesNotMatch(await failure.text(), /private provider detail/);
});

test('team notes round-trip through the server and the demo file', async t => {
  const { analyst, demoDirectory } = fixture(t);
  const url = await devServer(t, analyst) + '/api/memories';
  const response = await fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note: 'Check dates.', scope: 'team' }),
  });
  const [note] = JSON.parse(readFileSync(join(demoDirectory, 'memories.json'), 'utf8'));
  assert.deepEqual(await response.json(), { memory: note, status: 'saved' });
  assert.deepEqual(await (await fetch(url)).json(), { memories: [note] });
  const remove = () => fetch(url + '/' + note.id, { method: 'DELETE' });
  assert.deepEqual(await (await remove()).json(), { memories: [] });
  assert.equal((await remove()).status, 404);
});

test('CLI prints the answer and SQL, removes its session, and keeps errors private', async t => {
  let deleted = false;
  const base = await listen(t, createServer((req, res) => {
    if (req.method === 'DELETE') deleted = true;
    if (req.url === '/agents/sessions') {
      if (deleted) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        return res.end(JSON.stringify({ error: { message: 'private provider detail' } }));
      }
      res.writeHead(200, { 'Content-Type': 'text/event-stream' });
      return res.end(events({ text: '5', calls: [{ name: 'query_warehouse', args: { sql: 'SELECT 5' } }] }));
    }
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end('{}');
  }));
  const run = () => promisify(execFile)(process.execPath, ['main.ts', '--demo', '--prompt', 'Count signups.'], {
    cwd: import.meta.dirname, env: { OPENAI_API_KEY: 'offline', OPENAI_BASE_URL: base },
  });
  assert.equal((await run()).stdout.trim(), '5\n\nSQL executed:\nSELECT 5');
  assert.ok(deleted);
  await assert.rejects(run(), (error: Error) => {
    assert.match(error.message, /Agents API request failed/);
    assert.doesNotMatch(error.message, /private provider detail/);
    return true;
  });
});
