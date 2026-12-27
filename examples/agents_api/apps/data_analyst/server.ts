import { lstatSync, readFileSync } from 'node:fs';
import { createServer, type IncomingMessage } from 'node:http';
import { join } from 'node:path';
import { QuestionError, type DataAnalyst } from './agent.ts';

function regularFile(path: string) {
  return lstatSync(path, { throwIfNoEntry: false })?.isFile();
}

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

export function createApp(analyst: DataAnalyst, dist = join(import.meta.dirname, 'dist')) {
  const { memory } = analyst.warehouse;
  return createServer(async (request, response) => {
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
    if (request.method === 'GET' && (path === '/' || path === '/app.js')) {
      try {
        const script = join(dist, 'app.js');
        const page = join(dist, 'index.html');
        if (!lstatSync(dist).isDirectory() || !regularFile(script) || !regularFile(page)) {
          throw new Error('Incomplete UI build.');
        }
        const data = readFileSync(path === '/' ? page : script);
        response.setHeader('Content-Type', path === '/' ? 'text/html; charset=utf-8' : 'text/javascript');
        response.setHeader('Cache-Control', 'no-cache');
        return response.end(data);
      } catch {
        return json(503, { detail: 'Web UI missing. Restart with npm start to rebuild it.' });
      }
    }

    try {
      if (request.method === 'GET' && path === '/api/warehouse') {
        return json(200, await analyst.warehouse.summary());
      }
      if (request.method === 'GET' && path === '/api/memories') {
        return json(200, { memories: memory.list() });
      }
      if (request.method === 'DELETE' && path?.startsWith('/api/memories/')) {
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
        return json(200, await analyst.answer(question, conversation_id ?? undefined));
      }
      return json(404, { detail: 'Not found.' });
    } catch (error) {
      if (error instanceof QuestionError) return json(400, { detail: error.message });
      return json(502, { detail: 'The analyst could not complete this request.' });
    }
  });
}
