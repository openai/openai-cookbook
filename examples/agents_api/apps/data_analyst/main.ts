import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { parseArgs } from 'node:util';
import OpenAI from 'openai';
import { DataAnalyst } from './agent.ts';
import { Warehouse } from './warehouse.ts';

const usage = `npm start                              Start Vite with synthetic signups.
npm start -- --warehouse                Connect to WAREHOUSE_URL.
npm start -- [--demo] --prompt "QUESTION"
  --demo    Use synthetic data for a CLI question. CLI questions use the paid API.
  --prompt  Ask one question and print the answer and SQL instead of starting the UI.
  --port    Choose a local web server port.`;

// Vite reloads its configuration in a separate module instance.
class SetupError extends Error {
  name = 'SetupError';
}

export function openAnalyst(demo: boolean) {
  const envFile = join(import.meta.dirname, '.env');
  if (!demo && existsSync(envFile)) process.loadEnvFile(envFile);
  const client = process.env.OPENAI_API_KEY ? new OpenAI() : undefined;
  if (!demo && !client) throw new SetupError('Set OPENAI_API_KEY before connecting to a warehouse.');
  const demoDirectory = demo ? mkdtempSync(join(tmpdir(), 'data-analyst-')) : undefined;
  const warehouse = new Warehouse({ demoDirectory });
  const analyst = client && new DataAnalyst(client, warehouse);

  // The Vite CLI can exit before its close hooks run if the port is busy.
  function removeDemo() {
    if (demoDirectory) rmSync(demoDirectory, { recursive: true, force: true });
  }
  process.once('exit', removeDemo);
  async function close() {
    try {
      await analyst?.close();
    } catch {
      console.error('Check for Agents API sessions that may still need cleanup.');
      process.exitCode = 1;
    } finally {
      process.off('exit', removeDemo);
      removeDemo();
    }
  }
  return { analyst, warehouse, close };
}

async function main() {
  const { values: { demo, warehouse, prompt, help, port } } = parseArgs({
    options: {
      demo: { type: 'boolean' },
      warehouse: { type: 'boolean' },
      prompt: { type: 'string' },
      help: { type: 'boolean', short: 'h' },
      port: { type: 'string', default: '8000' },
    },
  });
  if (help) return console.log(usage);
  if (demo && warehouse) throw new SetupError('Choose either --demo or --warehouse.');
  if (prompt !== undefined && !prompt.trim()) throw new SetupError('Enter a non-empty question for --prompt.');
  const portNumber = Number(port);
  if (!Number.isInteger(portNumber) || portNumber < 1 || portNumber > 65535) throw new SetupError('Invalid port.');

  if (prompt === undefined) {
    const { createServer } = await import('vite');
    const server = await createServer({
      configFile: join(import.meta.dirname, 'vite.config.ts'),
      mode: warehouse ? 'warehouse' : 'demo',
      server: { port: portNumber },
    });
    try {
      await server.listen();
    } catch {
      await server.close();
      throw new SetupError(`Could not start Vite on port ${portNumber}. Choose another with --port.`);
    }
    server.printUrls();
    return;
  }

  const { analyst, close } = openAnalyst(Boolean(demo));
  try {
    if (!analyst) throw new SetupError('Set OPENAI_API_KEY before asking a CLI question.');
    const result = await analyst.answer(prompt);
    console.log(result.answer);
    if (result.queries.length) console.log('\nSQL executed:\n' + result.queries.join('\n'));
  } finally {
    await close();
  }
}

if (import.meta.main) {
  main().catch((error: NodeJS.ErrnoException) => {
    // Never print provider responses, SQL, connection strings or credentials.
    if (error instanceof OpenAI.OpenAIError) {
      console.error('Agents API request failed. Check OPENAI_API_KEY, session permissions and model access.');
    } else if (error?.code?.startsWith('ERR_PARSE_ARGS')) {
      console.error(usage);
    } else if (error?.name === 'SetupError') {
      console.error(error.message);
    } else {
      console.error('Could not run the analyst. Check WAREHOUSE_URL, DATA_AGENT_CONTEXT and file permissions.');
    }
    process.exitCode = 1;
  });
}
