import { DurableObject } from "cloudflare:workers";

interface Env {
  WORKBENCH?: DurableObjectNamespace<WorkbenchContainer>;
  WORKBENCH_IMAGE?: string;
  PUBLIC_HOST?: string;
}

type ExportBindings = {
  WorkbenchContainer: DurableObjectNamespace<WorkbenchContainer>;
};

const PORT = 8080;
const INACTIVITY_TIMEOUT_MS = 10 * 60 * 1000;
const PUBLIC_HOST = "document-retrieval-ops-workbench.workbench-demos.workers.dev";

export class WorkbenchContainer extends DurableObject<Env> {
  private starting: Promise<void> | undefined;

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    if (ctx.container?.running) {
      void ctx.blockConcurrencyWhile(() =>
        ctx.container!.setInactivityTimeout(INACTIVITY_TIMEOUT_MS),
      );
    }
  }

  async fetch(request: Request): Promise<Response> {
    this.starting ??= this.startAndWaitForPort().finally(() => {
      this.starting = undefined;
    });
    await this.starting;

    const publicUrl = new URL(request.url);
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    forwarded.headers.set("x-forwarded-host", publicUrl.host);
    forwarded.headers.set("x-forwarded-proto", publicUrl.protocol.slice(0, -1));
    return this.ctx.container!.getTcpPort(PORT).fetch(forwarded);
  }

  private async startAndWaitForPort(): Promise<void> {
    const container = this.ctx.container!;
    if (!container.running) {
      const image = container.images?.base ?? this.env.WORKBENCH_IMAGE;
      if (!image) {
        throw new Error("No container image configured for WorkbenchContainer");
      }
      container.start({
        image,
        instance: "basic",
        enableInternet: false,
        env: {
          SHINY_WEBSOCKET_CHECK_ORIGIN: "enforce",
          SHINY_WEBSOCKET_ALLOWED_ORIGINS: this.env.PUBLIC_HOST ?? PUBLIC_HOST,
        },
      });
    }
    await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);

    const port = container.getTcpPort(PORT);
    let lastError: unknown;
    for (let attempt = 0; attempt < 100; attempt++) {
      try {
        const response = await port.fetch("http://container/", {
          signal: AbortSignal.timeout(1000),
        });
        await response.body?.cancel();
        if (response.ok) return;
      } catch (error) {
        lastError = error;
      }
      await scheduler.wait(200);
    }
    throw new Error("Container did not become ready on port 8080", {
      cause: lastError,
    });
  }
}

export default {
  fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/_health") {
      return Promise.resolve(new Response("ok"));
    }
    const namespace =
      env.WORKBENCH ?? (ctx.exports as unknown as ExportBindings).WorkbenchContainer;
    return namespace.getByName("primary").fetch(request);
  },
} satisfies ExportedHandler<Env>;
