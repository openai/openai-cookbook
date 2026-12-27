# Build a data analyst with the Agents API

Ask how many signups became paying customers, inspect the SQL, then narrow the question to one segment. This TypeScript example uses [function tools](https://developers.openai.com/api/docs/guides/agents-api/tools/functions) to query a database you control. The Agents API keeps the conversation in one session. Your application decides which tables and business definitions the model can see.

The example draws on [OpenAI’s in-house data agent](https://openai.com/index/inside-our-in-house-data-agent/). Start with eight synthetic signups so you can check the answer yourself.

![How the analyst discovers tables, checks business definitions, runs SQL and saves corrections.](assets/workflow.svg)

## Check the example offline

Install Node.js 26 with npm. From the repository root, switch to the sample directory and install its locked dependencies. Run all remaining commands in that directory.

```bash
cd examples/agents_api/apps/data_analyst
npm ci --ignore-scripts
npm test
npm run build
```

The tests use in-memory SQLite, simulated Agents API streams and a mock PostgreSQL client. They require no API key or warehouse account. The build type-checks the sample and uses Vite to write the production UI to `web/dist/`.

The tests check the signup counts, read-only access, conversation ownership, overlapping requests, cross-origin requests, failed turns, session cleanup and who can save a correction.

## Try the live demo

Use an application key with `api.agents.read`, `api.agents.write` and `api.responses.write`. Export it as `OPENAI_API_KEY` in your terminal. See the [Agents API quickstart](https://developers.openai.com/api/docs/guides/agents-api/quickstart) for setup. The default model is `gpt-6.3-astra`. Set `OPENAI_MODEL` to choose another [supported model](https://developers.openai.com/api/docs/guides/agents-api/configuration#choose-a-model) with access to the same tools.

**Each question incurs API charges.** The application sends the question and tool results to OpenAI. Demo mode ignores your warehouse URL, context file and saved corrections. It keeps synthetic signups in memory and stores demo corrections in a temporary directory. Each demo query runs in a separate Node.js process with a three-second timeout and a 64 KiB limit on SQLite values. The CLI deletes its API session when the question finishes. The web application deletes its sessions and removes the demo directory on normal shutdown.

Ask for a count from the terminal.

```bash
npm start -- --demo --prompt \
  "How many paid signups are there? Run a SQL count and give the answer as a digit."
```

Look for **5 paid signups** and the SQL that produced the count. The table contains eight rows. Five have `paid = 1`.

To try a follow-up, start the Vite dev server. It uses the synthetic signups by default. You can edit the UI in `web/` and see changes in the browser without running a build.

```bash
npm run dev
```

If port 8000 is busy, run `npm run dev -- --port 8001` and use the address Vite prints.

1. Open [the local analyst](http://127.0.0.1:8000) and ask “How many signups were paid?”
2. Ask “Only include enterprise signups. Run a new SQL count with a segment filter.” You should now see **3**. Check that the query includes both the paid and enterprise conditions.
3. Enter `Remember: Count only paid signups when I ask for conversions.` Check that the personal correction appears in the memory panel.
4. Stop the server with Ctrl+C. If the process terminates abruptly, check for any sessions that still need cleanup.

To test the production UI locally, stop the dev server, then run `npm run build` followed by `npm run preview`. The preview uses the same server-side tools and demo data. Questions still incur API charges.

## Connect a warehouse

Use a dedicated PostgreSQL role with `SELECT` access only to approved views or tables. Restrict privileges on functions as well. Test with a disposable dataset first. The app starts a read-only transaction for each operation and sets a 30-second statement timeout. A SQL prefix check alone cannot enforce permissions.

Review what you can share before connecting a warehouse. Tool results can include column names, returned rows, definitions, saved notes and query history. The sample runs on the loopback interface for one local analyst. Keep it private. A shared service needs authentication, access checks, separate storage and limits on usage.

Set `WAREHOUSE_URL` to your PostgreSQL connection string. You can export the variables in your shell or copy [the example environment file](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/.env.example) to `.env` in the sample directory and fill in the values locally. Keep credentials out of source control. Demo mode skips this file.

Optionally set `DATA_AGENT_CONTEXT` to the path of a reviewed JSON file. Adapt [the sample context](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/context.example.json) to your schema. Use fully qualified table names, describe metric filters, and review historical queries before relying on them. A query that counts all signups needs a date filter to answer a weekly question.

Start Vite in warehouse mode to connect to PostgreSQL. To query an existing SQLite file instead, set `WAREHOUSE_URL` to its absolute URL, such as `sqlite:///tmp/signups.db`. The app opens the file read-only.

```bash
npm run dev -- --mode warehouse
```

For a single warehouse question from the CLI, omit `--demo`. Adapt this question to your own tables.

```bash
npm start -- --prompt \
  "Count all rows in analytics.subscriptions. Run a SQL count and give the answer as digits."
```

## How the analyst works

The [Vite configuration](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/vite.config.ts) serves the UI and attaches the [analyst API](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/server.ts) to the same origin in development and preview. The browser sends questions to `/api/ask`. The OpenAI key, warehouse connection and saved notes file stay on the server.

[The application](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/main.ts) creates the OpenAI client and configures the warehouse. [The analyst](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/agent.ts) registers four tools.

| Tool | What the application does |
| --- | --- |
| `search_tables` | Finds matching tables and reads their column names and types. |
| `search_context` | Looks up definitions, past queries, documents and saved corrections. |
| `query_warehouse` | Runs one query, records the SQL and returns up to 100 rows. Use SQL aggregates to count the whole table. |
| `save_memory` | Saves a personal correction only when the current message begins with `Remember:`. The application takes the text directly from that message. |

On the first turn, `client.beta.agents.sessions.create()` starts a session. The app sets `environment: { type: 'none' }` because Node.js runs the tools locally. Tool search makes the memory function available on demand. Programmatic tool calling lets the agent combine results.

For a follow-up, the app looks up the session ID for this conversation. The TypeScript SDK dispatches calls to the same four `toolHandlers` on both streams. The following excerpt from the analyst shows how the app gets the completed answer.

```ts
const input = { input: question, toolHandlers };
const stream = previous
  ? this.sessions.stream(previous.session, input)
  : await this.sessions.create({
      ...input,
      agent: {
        model: process.env.OPENAI_MODEL || 'gpt-6.3-astra',
        instructions: `${instructions}\nDatabase engine: ${this.warehouse.engine}.`,
        tools,
      },
      environment: { type: 'none' },
      stream: true,
    });
const result = await stream.finalResult();
```

The app records `result.session_id` for cleanup and displays `result.output_text` with the SQL executed during this turn. Check that SQL against [the warehouse implementation](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/warehouse.ts) and your data.

A session carries conversation history. [The memory store](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/data_analyst/memory.ts) keeps corrections across conversations. Use **Save for the team** to write a shared note directly from the local form. In warehouse mode, notes persist in `examples/agents_api/apps/data_analyst/memories.json`. Remove a correction from the panel when it no longer applies. Removing a note does not erase information already included in an API session.

## Maintenance

If the build fails, confirm that `node --version` reports Node.js 26, then rerun `npm ci --ignore-scripts` and `npm run build` in the sample directory. The dev server works without a build. If the preview reports missing assets, rebuild before restarting it.

Check the offline tests and both live demo counts when the model or SDK changes. The [sample catalog](https://github.com/openai/openai-cookbook/blob/main/.github/sample-catalog.json) lists it as a candidate pending a confirmed maintainer and next review date.
