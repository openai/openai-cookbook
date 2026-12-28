import { fork } from 'node:child_process';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPathBuffer } from 'node:url';

type Query = { url?: string; sql: string; params?: string[]; limit?: number };

// SQLite can spend unbounded time on an aggregate before returning its first row.
// Run it outside the server so a timeout can stop even a synchronous native call.
export function sqlite(query: Query): Promise<Record<string, unknown>[]> {
  return new Promise((resolve, reject) => {
    const child = fork(import.meta.filename, {
      timeout: 3000, killSignal: 'SIGKILL', env: {}, execArgv: [], silent: true,
    });
    child.once('error', reject);
    child.once('message', resolve);
    child.once('exit', () => reject(new Error('SQLite query failed or timed out.')));
    child.send(query);
  });
}

function execute({ url, sql, params = [], limit }: Query) {
  // Decode percent escapes once, preserving native filename bytes on POSIX.
  const db = url
    ? new DatabaseSync(fileURLToPathBuffer(url.replace(/^sqlite:/, 'file:')), { readOnly: true })
    : new DatabaseSync(':memory:', { limits: { length: 64 * 1024 } });
  try {
    if (!url) {
      db.exec(`
        CREATE TABLE signups (segment TEXT, channel TEXT, paid INTEGER);
        INSERT INTO signups VALUES
          ('enterprise', 'web', 1), ('enterprise', 'mobile', 1),
          ('enterprise', 'web', 1), ('enterprise', 'mobile', 0),
          ('standard', 'web', 1), ('standard', 'mobile', 0),
          ('standard', 'mobile', 1), ('standard', 'web', 0);
      `);
    }
    db.exec('PRAGMA query_only = ON');
    const rows = [];
    const statement = db.prepare(sql);
    statement.setReadBigInts(true);
    for (const row of statement.iterate(...params)) {
      // JSON and child-process messages cannot represent bigint values directly.
      for (const [key, value] of Object.entries(row)) {
        if (typeof value === 'bigint') {
          row[key] = Number.isSafeInteger(Number(value)) ? Number(value) : value.toString();
        }
      }
      rows.push(row);
      if (rows.length === limit) break;
    }
    return rows;
  } finally {
    db.close();
  }
}

if (import.meta.main) {
  process.once('message', (query: Query) => process.send!(execute(query)));
}
