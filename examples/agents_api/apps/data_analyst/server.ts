import type { IncomingMessage } from 'node:http';
import type { Connect } from 'vite';
import { QuestionError, type DataAnalyst } from './agent.ts';
import type { Warehouse } from './warehouse.ts';

async function readBody(request: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 1024 * 1024) throw new QuestionError('Request too large.');
    chunks.push(chunk);
  }
  try {
    const value = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  } catch {
    // Keep raw request data out of the response.
  }
  throw new QuestionError('Expected a JSON object.');
}

// Without a key, the demo only runs these fixed queries on synthetic data.
const paid = 'SELECT COUNT(*) AS signups FROM signups WHERE paid = 1';
const examples = new Map([
  ['How many signups were paid?', paid],
  ['Compare paid signups by channel.',
    'SELECT channel, COUNT(*) AS signups FROM signups WHERE paid = 1 GROUP BY channel ORDER BY channel'],
  ['Only include enterprise signups. Run a new SQL count with a segment filter.',
    paid + " AND segment = 'enterprise'"],
]);

async function offlineAnswer(warehouse: Warehouse, question: string) {
  const prefix = 'Remember:';
  const sql = examples.get(question.trim());
  const queries = [];
  let answer = 'Choose one of the three example questions, or restart with OPENAI_API_KEY to ask your own.';
  if (sql) {
    const result = await warehouse.query(sql);
    queries.push(result.sql);
    answer = result.rows.map(row => `${row.channel ?? 'Paid signups'}: ${row.signups}`).join('\n');
  } else if (question.startsWith(prefix) && question.slice(prefix.length).trim()) {
    warehouse.memory.save(question.slice(prefix.length), 'personal');
    answer = 'Saved the personal correction.';
  }
  return { answer, queries, memories: warehouse.memory.list() };
}

export function analystApi(warehouse: Warehouse, analyst?: DataAnalyst): Connect.NextHandleFunction {
  const { memory } = warehouse;
  return async (request, response, next) => {
    function json(status: number, data: object) {
      response.writeHead(status, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify(data));
    }

    // Only the loopback UI may spend the local analyst's API budget.
    const { host, origin } = request.headers;
    const port = request.socket.localPort;
    if (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) {
      return json(400, { detail: 'Invalid host.' });
    }
    if (origin !== undefined && origin !== `http://${host}`) {
      return json(403, { detail: 'Invalid origin.' });
    }

    const path = request.url?.split('?')[0];
    if (!path?.startsWith('/api/')) return next();

    try {
      if (request.method === 'GET' && path === '/api/warehouse') {
        return json(200, { ...await warehouse.summary(), offline: !analyst });
      }
      if (request.method === 'GET' && path === '/api/memories') {
        return json(200, { memories: memory.list() });
      }
      if (request.method === 'DELETE' && path.startsWith('/api/memories/')) {
        const id = path.slice('/api/memories/'.length);
        if (!memory.delete(id)) return json(404, { detail: 'Memory not found.' });
        return json(200, { memories: memory.list() });
      }
      if (request.method === 'POST' && (path === '/api/ask' || path === '/api/memories')) {
        if (request.headers['content-type']?.split(';')[0] !== 'application/json') {
          return json(415, { detail: 'Expected application/json.' });
        }
        const body = await readBody(request);
        if (path === '/api/memories') {
          const { note, scope = 'personal' } = body;
          if (typeof note !== 'string' || !note.trim() || (scope !== 'personal' && scope !== 'team')) {
            return json(400, { detail: 'Enter a note and choose personal or team.' });
          }
          return json(200, memory.save(note, scope));
        }
        const { question, conversation_id } = body;
        if (typeof question !== 'string' || (conversation_id != null && typeof conversation_id !== 'string')) {
          return json(422, { detail: 'Invalid question or conversation ID.' });
        }
        if (!analyst) return json(200, await offlineAnswer(warehouse, question));
        return json(200, await analyst.answer(question, conversation_id ?? undefined));
      }
      return json(404, { detail: 'Not found.' });
    } catch (error) {
      if (error instanceof QuestionError) return json(400, { detail: error.message });
      return json(502, { detail: 'The analyst could not complete this request.' });
    }
  };
}
