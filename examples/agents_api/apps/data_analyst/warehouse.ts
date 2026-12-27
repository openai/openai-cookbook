import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { Client } from 'pg';
import { MemoryStore, relevant } from './memory.ts';
import { sqlite } from './sqlite.ts';

export const maxRows = 100;
type Row = Record<string, unknown>;
type Context = Record<string, Row[]>;
type Options = { demoDirectory?: string; url?: string; context?: Context; memoryPath?: string };

export class Warehouse {
  readonly engine: 'SQLite' | 'PostgreSQL';
  readonly memory: MemoryStore;
  private readonly context: Context;
  private readonly url?: string;

  constructor(options: Options = {}) {
    if (options.demoDirectory) {
      this.engine = 'SQLite';
      this.context = { metrics: [{ name: 'paid signups', definition: 'Count rows with paid = 1.' }] };
      this.memory = new MemoryStore(join(options.demoDirectory, 'memories.json'));
      return;
    }

    this.url = options.url || process.env.WAREHOUSE_URL;
    if (!this.url || !/^(postgres(ql)?:\/\/|sqlite:\/)/.test(this.url)) {
      throw new Error('Set WAREHOUSE_URL to a postgresql:// or sqlite:/// URL.');
    }
    this.engine = this.url.startsWith('sqlite:') ? 'SQLite' : 'PostgreSQL';
    const path = process.env.DATA_AGENT_CONTEXT;
    this.context = options.context ?? (path ? JSON.parse(readFileSync(path, 'utf8')) : {});
    this.memory = new MemoryStore(options.memoryPath ?? join(import.meta.dirname, 'memories.json'));
  }

  private async read(sql: string, params: string[] = [], limit?: number): Promise<Row[]> {
    if (this.engine === 'SQLite') return sqlite({ url: this.url, sql, params, limit });

    // Give each operation a fresh read-only transaction. Never reuse model-controlled session state.
    const db = new Client({ connectionString: this.url });
    try {
      await db.connect();
      await db.query('BEGIN READ ONLY');
      await db.query("SET LOCAL statement_timeout = '30s'");
      if (!limit) return (await db.query<Row>(sql, params)).rows;

      // A cursor bounds the rows transferred even when the SQL has no LIMIT.
      await db.query(`DECLARE results NO SCROLL CURSOR FOR ${sql}`);
      return (await db.query<Row>(`FETCH FORWARD ${limit} FROM results`)).rows;
    } finally {
      // Closing the connection rolls back the transaction, including after a query error.
      await db.end();
    }
  }

  private records(section: string) {
    const records = this.context[section];
    return Array.isArray(records) ? records.filter(row => row && typeof row === 'object') : [];
  }

  async tableNames() {
    const rows = await this.read(this.engine === 'SQLite'
      ? `SELECT name FROM sqlite_master
         WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY name`
      : `SELECT table_schema || '.' || table_name AS name FROM information_schema.tables
         WHERE table_schema NOT IN ('information_schema', 'pg_catalog')
         AND table_type IN ('BASE TABLE', 'VIEW') ORDER BY table_schema, table_name`);
    return rows.map(row => String(row.name));
  }

  tableContext(name: string) {
    const tables = this.records('tables');
    const exact = tables.find(row => row.name === name);
    const fallback = tables.find(row => row.name === name.split('.').at(-1));
    return { ...(exact ?? fallback), name };
  }

  private async columns(name: string) {
    const rows = this.engine === 'SQLite'
      ? await this.read('SELECT name, type, NOT "notnull" AS nullable FROM pragma_table_info(?)', [name])
      : await this.read(
          `SELECT column_name AS name, data_type AS type, is_nullable = 'YES' AS nullable
           FROM information_schema.columns
           WHERE table_schema = $1 AND table_name = $2 ORDER BY ordinal_position`,
          [name.slice(0, name.indexOf('.')), name.slice(name.indexOf('.') + 1)],
        );
    return rows.map(({ name, type, nullable }) => ({ name, type, nullable: Boolean(nullable) }));
  }

  async searchTables(query: string) {
    const tables = [];
    for (const name of await this.tableNames()) {
      const context = this.tableContext(name);
      if (relevant(context, query)) tables.push({ ...context, columns: await this.columns(name) });
      if (tables.length === 20) break;
    }
    return { tables };
  }

  searchContext(query: string, user = 'analyst') {
    const search = (section: string) => this.records(section).filter(row => relevant(row, query)).slice(0, 10);
    return {
      metrics: search('metrics'), documents: search('documents'),
      queries: search('query_history'), memories: this.memory.search(query, user),
    };
  }

  async query(statement: string) {
    const sql = statement.trim().replace(/;+$/, '');
    if (!/^(SELECT|WITH)\b/i.test(sql) || sql.includes(';') || sql.includes('\0')) {
      throw new Error('Only one read-only SELECT query is allowed.');
    }
    // Look one row past the cap without modifying the query's LIMIT or OFFSET.
    const result = await this.read(sql, [], maxRows + 1);
    const rows = result.slice(0, maxRows);
    return { sql, rows, row_count: rows.length, truncated: result.length > maxRows };
  }

  async summary() {
    return {
      engine: this.engine, tables: (await this.tableNames()).length,
      metrics: this.records('metrics').length, documents: this.records('documents').length,
      memories: this.memory.list().length,
    };
  }
}
