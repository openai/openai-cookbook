import { Files } from "@cloudflare/sandbox";
import { DurableObject } from "cloudflare:workers";

// Durable Object scheduling doesn't support Wrangler's max_instances.
// One coordinator per Worker keeps the same four-container budget.
export class Capacity extends DurableObject {
  claim(id: string) {
    const active = new Map(this.ctx.storage.kv.list());
    if (active.has(id)) return;
    if (active.size >= 4) throw new Error("Sandbox capacity reached");
    this.ctx.storage.kv.put(id, true);
  }

  release(id: string) {
    this.ctx.storage.kv.delete(id);
  }
}

interface Env {
  Capacity: DurableObjectNamespace<Capacity>;
  OPENAI_EXECUTOR_API_KEY: string;
  SANDBOX_IDLE_MINUTES: "10" | "30";
}

export class Sandbox extends DurableObject<Env> {
  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    // The platform forgets this timeout when the Durable Object restarts.
    const container = ctx.container;
    if (container?.running) {
      void ctx.blockConcurrencyWhile(() =>
        container.setInactivityTimeout(this.idleMs),
      );
    }
  }

  private get idleMs() {
    return Number(this.env.SANDBOX_IDLE_MINUTES) * 60_000;
  }

  private get container() {
    const container = this.ctx.container;
    if (!container) throw new Error("Sandbox container is not configured");
    return container;
  }

  private async stop() {
    if (this.container.running) await this.container.destroy();
    await this.env.Capacity.getByName("pool").release(this.ctx.id.toString());
    await this.ctx.storage.deleteAlarm();
  }

  async destroy() {
    await this.ctx.blockConcurrencyWhile(() => this.stop());
  }

  async alarm() {
    // A newer start may have rescheduled cleanup while this alarm was queued.
    await this.ctx.blockConcurrencyWhile(async () => {
      if ((await this.ctx.storage.getAlarm()) === null) await this.stop();
    });
  }

  async start(environment: { id: string; remote_url: string }, brief?: string) {
    if (!this.env.OPENAI_EXECUTOR_API_KEY) {
      throw new Error("Missing executor key");
    }
    const container = this.container;
    await this.ctx.blockConcurrencyWhile(async () => {
      // Arm cleanup before claiming a slot, including on interrupted starts.
      await this.ctx.storage.setAlarm(Date.now() + this.idleMs);
      try {
        await this.env.Capacity.getByName("pool").claim(this.ctx.id.toString());
        if (!container.running) {
          container.start({
            image: container.images.sandbox,
            instance: "lite",
            enableInternet: true,
          });
        }
        await container.setInactivityTimeout(this.idleMs);
      } catch (error) {
        await this.stop();
        throw error;
      }
    });
    if (brief) await new Files(container).writeFile("/workspace/brief.txt", brief);

    // Ignore both streams so the executor can outlive the request.
    await container.exec(
      [
        "flock",
        "-n",
        "/tmp/codex-executor.lock",
        "codex",
        "exec-server",
        "--remote",
        environment.remote_url,
        "--environment-id",
        environment.id,
      ],
      {
        cwd: "/workspace",
        env: { CODEX_API_KEY: this.env.OPENAI_EXECUTOR_API_KEY },
        stdout: "ignore",
        stderr: "ignore",
      },
    );
  }

  async readPlan() {
    if (!this.container.running) {
      return new Response("Sandbox stopped", { status: 404 });
    }
    const file = await new Files(this.container).readFile("/workspace/plan.md");
    return new Response(file.body, {
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  }
}
