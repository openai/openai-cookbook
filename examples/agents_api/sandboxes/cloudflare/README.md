# Cloudflare sandboxes

Choose who starts and reconnects the executor:

- [Application-managed](application_managed/README.md): a Python application calls
  authenticated Worker routes to start a sandbox, read its output, and destroy it.
- [Webhook-managed](webhook_managed/README.md): a signed OpenAI webhook wakes a
  Durable Object controller that provisions and reconnects the sandbox.

Both modes share the `Dockerfile`, npm dependencies, TypeScript configuration,
and `executor.ts`. Each mode keeps its own Worker entrypoint and Wrangler
configuration because authentication and lifecycle management differ.

## Prerequisites

Use a Cloudflare account with Workers Paid and Containers enabled, Node.js 24,
and Docker running for image builds. In each mode's `wrangler.jsonc`, choose
unique names for both the Worker (`name`) and its container application
(`containers[0].name`). Each Worker allows up to four active sandboxes.

Deploy to a fresh Worker. Switching an existing Sandbox 0.12 deployment to
Durable Object scheduling ends running commands and leaves files behind in the
old containers. Review [Cloudflare's migration guide](https://developers.cloudflare.com/sandbox/sdk/migrate/plan-the-move/)
before moving an existing deployment. The switch is irreversible.

Install and check both Workers from this directory:

```bash
npm ci
npm run check
npx wrangler login
```

Keep the `@cloudflare/sandbox` version in `package.json` and the image tag
that supplies `sandbox-shim` in the `Dockerfile` in sync. The Worker passes
a separate, restricted `OPENAI_EXECUTOR_API_KEY` only to the executor process.
Keep the application and session-read keys out of the container.

Follow a mode's README for its configuration, deployment, and cleanup commands.
