import { once } from 'node:events';
import { existsSync, lstatSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { parseArgs } from 'node:util';
import OpenAI from 'openai';
import { DataAnalyst } from './agent.ts';
import { createApp } from './server.ts';
import { Warehouse } from './warehouse.ts';

const usage = `npm start -- [--demo] [--prompt "QUESTION"] [--port 8000]
  --demo    Use synthetic data and temporary notes. Questions still use the paid API.
  --prompt  Ask one question and print the answer and SQL instead of starting the UI.
  --port    Choose a local web server port.`;

class SetupError extends Error {}

async function serve(analyst: DataAnalyst, port: number) {
  const server = createApp(analyst);
  server.listen(port, '127.0.0.1');
  await once(server, 'listening');
  console.log(`Data analyst running at http://127.0.0.1:${port}`);
  const stop = () => server.close();
  process.once('SIGINT', stop);
  process.once('SIGTERM', stop);
  await once(server, 'close');
}

async function main() {
  const { values: { demo, prompt, help, port } } = parseArgs({
    options: {
      demo: { type: 'boolean' },
      prompt: { type: 'string' },
      help: { type: 'boolean', short: 'h' },
      port: { type: 'string', default: '8000' },
    },
  });
  if (help) return console.log(usage);
  if (prompt !== undefined && !prompt.trim()) throw new SetupError('Enter a non-empty question for --prompt.');
  const portNumber = Number(port);
  if (!Number.isInteger(portNumber) || portNumber < 1 || portNumber > 65535) throw new SetupError('Invalid port.');

  if (prompt === undefined) {
    const dist = join(import.meta.dirname, 'dist');
    if (existsSync(dist) && !lstatSync(dist).isDirectory()) throw new SetupError('Expected a local dist directory.');
    try {
      const { build } = await import('vite');
      await build({ root: import.meta.dirname, logLevel: 'warn' });
    } catch {
      throw new SetupError('UI build failed. Run npm ci --ignore-scripts and npm run build with Node.js 26.');
    }
  }
  const envFile = join(import.meta.dirname, '.env');
  if (!demo && existsSync(envFile)) process.loadEnvFile(envFile);
  if (!process.env.OPENAI_API_KEY) throw new SetupError('Set OPENAI_API_KEY before starting the analyst.');

  const demoDirectory = demo ? mkdtempSync(join(tmpdir(), 'data-analyst-')) : undefined;
  let analyst: DataAnalyst | undefined;
  try {
    analyst = new DataAnalyst(new OpenAI(), new Warehouse({ demoDirectory }));
    if (prompt === undefined) {
      await serve(analyst, portNumber);
    } else {
      const result = await analyst.answer(prompt);
      console.log(result.answer);
      if (result.queries.length) console.log('\nSQL executed:\n' + result.queries.join('\n'));
    }
  } finally {
    try {
      await analyst?.close();
    } catch {
      console.error('Check for Agents API sessions that may still need cleanup.');
      process.exitCode = 1;
    }
    if (demoDirectory) rmSync(demoDirectory, { recursive: true, force: true });
  }
}

main().catch((error: NodeJS.ErrnoException) => {
  // Never print provider responses, SQL, connection strings or credentials.
  if (error instanceof OpenAI.OpenAIError) {
    console.error('Agents API request failed. Check OPENAI_API_KEY, session permissions and model access.');
  } else if (error?.code === 'EADDRINUSE') {
    console.error('Port in use. Choose another with --port.');
  } else if (error?.code?.startsWith('ERR_PARSE_ARGS')) {
    console.error(usage);
  } else if (error instanceof SetupError) {
    console.error(error.message);
  } else {
    console.error('Could not run the analyst. Check WAREHOUSE_URL, DATA_AGENT_CONTEXT and file permissions.');
  }
  process.exitCode = 1;
});
