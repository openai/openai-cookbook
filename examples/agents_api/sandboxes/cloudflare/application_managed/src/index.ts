import type { Sandbox } from "../../executor";

export { Capacity, Sandbox } from "../../executor";

interface Env {
  Sandbox: DurableObjectNamespace<Sandbox>;
  SANDBOX_CONTROL_TOKEN: string;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (
      !env.SANDBOX_CONTROL_TOKEN ||
      request.headers.get("authorization") !== `Bearer ${env.SANDBOX_CONTROL_TOKEN}`
    ) {
      return new Response("Unauthorized", { status: 401 });
    }
    const match = new URL(request.url).pathname.match(
      /^\/sandboxes\/(sess_[A-Za-z0-9_-]+)(\/plan)?$/,
    );
    if (!match) return new Response("Not found", { status: 404 });

    const sandbox = env.Sandbox.getByName(match[1]);
    if (request.method === "DELETE" && !match[2]) {
      await sandbox.destroy();
      return Response.json({ deleted: true });
    }
    if (request.method === "GET" && match[2]) {
      return sandbox.readPlan();
    }
    if (request.method !== "POST" || match[2]) {
      return new Response("Method not allowed", { status: 405 });
    }
    const { environment_id, remote_url } = (await request.json()) as {
      environment_id?: string;
      remote_url?: string;
    };
    if (!environment_id || !/^ccarenv_[A-Za-z0-9_-]+$/.test(environment_id)) {
      return new Response("Invalid environment_id", { status: 400 });
    }
    if (!remote_url || !/^https:\/\/api\.openai\.com\/[A-Za-z0-9/_-]+$/.test(remote_url)) {
      return new Response("Invalid remote_url", { status: 400 });
    }
    await sandbox.start(
      { id: environment_id, remote_url },
      "Migrate a synchronous Python service to async without changing its API.\n",
    );
    return Response.json({ started: match[1] });
  },
};
