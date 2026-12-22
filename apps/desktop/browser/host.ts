import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { ServiceError } from "../../../packages/client-sdk/protocol";
import type { DiagnosticLog } from "../main/diagnostics";
import type { StudioWindow } from "../main/window";
import type { CoreClient } from "../transport/http";
import { SseDecoder } from "../transport/sse";
import { failure } from "../transport/errors";
import type { BrowserDisplay } from "../../../contracts/ipc/browser";
import { browserExecutionChannel, pairBrowser, reconnectBrowser, type BrowserPairing } from "./execution-channel";
import { NativeBrowserExecutions } from "./native-executions";
import { IsolatedBrowserExecutions } from "./isolated-executions";
import type { BrowserWorkerRuntime } from "./worker-process";
import { denyNetwork } from "./network";

const assets = [
  "actions.cjs",
  "form-evidence.cjs",
  "stored-backup.cjs",
  "observations.cjs",
  "schemas.json",
  "preview.cjs",
  "scenario-runner.cjs",
  "electron.cjs",
  "electron-touch.cjs",
  "electron-dialogs.cjs",
  "dialogs.cjs",
  "file-selection.cjs",
];

function canReconnect(error: unknown) {
  if (error instanceof ServiceError) return error.detail.retryable;
  if (!error || typeof error !== "object") return false;
  const { status, code } = error as { status?: number; code?: string };
  if (status) return status === 408 || status === 429 || status >= 500;
  return ["ECONNRESET", "ECONNABORTED", "EPIPE", "ETIMEDOUT", "ERR_STREAM_PREMATURE_CLOSE"].includes(code || "");
}

export class BrowserHost {
  private pairing?: BrowserPairing;
  private stop = new AbortController();
  private tasks = new Map<string, { controller: AbortController; done: Promise<void> }>();
  private readonly native: NativeBrowserExecutions | IsolatedBrowserExecutions;
  private error = "";
  private network?: Awaited<ReturnType<typeof denyNetwork>>;
  private draining: Promise<void> = Promise.resolve();
  private listener?: Promise<void>;
  private recovery?: Promise<void>;

  constructor(
    private window: StudioWindow,
    private root: string,
    scratch: string,
    private diagnostics?: DiagnosticLog,
    private workerRuntime?: BrowserWorkerRuntime,
  ) {
    this.native = workerRuntime
      ? new IsolatedBrowserExecutions(window, workerRuntime, scratch, () => this.notify(), diagnostics)
      : new NativeBrowserExecutions(window, root, scratch, () => this.notify(), diagnostics);
  }

  private notify() {
    if (!this.window.studioContents.isDestroyed())
      this.window.studioContents.send("studio:browser-state", this.state());
  }
  state() {
    return { available: !!this.pairing, error: this.error, ...this.native.state() };
  }

  display(
    sessionId: string, id: string | null, rectangle?: BrowserDisplay["rectangle"], offset?: BrowserDisplay["offset"],
  ) {
    return this.native.display(sessionId, id, rectangle, offset);
  }

  control(sessionId: string, id: string, finish: boolean) {
    return this.native.control(sessionId, id, finish);
  }

  async attach(client: CoreClient, key: string | null, legacyScratch?: string) {
    const previous = this.shutdown();
    const scope = new AbortController();
    this.stop = scope;
    await previous;
    if (scope.signal.aborted) return;
    this.error = "";
    if (!key) {
      this.notify();
      return;
    }
    try {
      const network = await denyNetwork();
      if (scope.signal.aborted) {
        await network.close();
        return;
      }
      this.network = network;
      const digest = createHash("sha256");
      for (const name of assets)
        digest.update(name + "\0").update(await readFile(join(this.root, name)));
      const loaded = createRequire(join(this.root, "package.json"));
      const hostDigest = createHash("sha256").update(await readFile(__filename));
      if (this.workerRuntime) {
        hostDigest.update("\0zeekagent-browser-worker.exe\0").update(await readFile(this.workerRuntime.executable));
      }
      const pair = await pairBrowser(client, key, {
        protocol: 1,
        electron: process.versions.electron,
        chromium: process.versions.chrome,
        sdk: loaded("playwright-core/package.json").version,
        assets: digest.digest("hex"),
        host: hostDigest.digest("hex"),
      }, scope.signal);
      if (!scope.signal.aborted) {
        if (this.native instanceof IsolatedBrowserExecutions)
          this.recovery = this.native.recover(scope.signal, legacyScratch);
        this.listener = this.watch(pair, network.rules, scope.signal);
      }
    } catch (error) {
      if (!scope.signal.aborted) throw error;
    }
  }
  async unavailable(error: unknown) {
    await this.shutdown();
    this.error =
      error instanceof Error
        ? error.message
        : "Browser host initialization failed.";
    this.notify();
  }
  private async watch(pair: BrowserPairing, proxyRules: string, signal: AbortSignal) {
    let recovering = false;
    let wait = 250;
    while (!signal.aborted) {
      try {
        if (recovering) {
          await delay(wait, undefined, { signal });
          wait = Math.min(5000, wait * 2);
          pair = await reconnectBrowser(pair, signal);
        }
        await this.listen(pair, proxyRules, signal, () => { wait = 250; });
        return;
      } catch (error) {
        if (signal.aborted) return;
        recovering = canReconnect(error);
        this.pairing = undefined;
        this.cancelExecutions();
        const message = recovering ? "Browser connection interrupted. Reconnecting…"
          : error instanceof Error ? error.message : "Browser host initialization failed.";
        if (this.error !== message) {
          this.error = message;
          this.notify();
        }
        if (!recovering) {
          const network = this.network;
          this.network = undefined;
          await network?.close();
          return;
        }
      }
    }
  }

  private async listen(pair: BrowserPairing, proxyRules: string, signal: AbortSignal, healthy: () => void) {
    const response = await pair.client.open(
      new URL(
        `/api/v1/browser-hosts/${pair.epoch}/events`,
        pair.client.endpoint,
      ),
      {
        signal,
        readTimeout: 15000,
        lane: "stream",
        headers: {
          "x-zeek-browser-key": pair.key,
          "x-zeek-browser-epoch": pair.epoch,
        },
      },
    );
    if (response.statusCode !== 200 || signal.aborted) {
      response.destroy();
      signal.throwIfAborted();
      throw Object.assign(new Error("Browser host event stream was rejected."), { status: response.statusCode });
    }
    if (response.headers["content-type"]?.split(";")[0].trim().toLowerCase() !== "text/event-stream") {
      response.destroy();
      throw failure("invalid_sse", "Browser host did not return an event stream.");
    }
    this.pairing = pair;
    this.error = "";
    this.notify();
    const decoder = new SseDecoder();
    let received = false;
    try {
      for await (const chunk of response) {
        if (!received) {
          received = true;
          healthy();
        }
        for (const frame of decoder.push(chunk)) {
          if (signal.aborted) return;
          const event = JSON.parse(frame.data);
          const id: string = event.execution_id;
          if (event.kind === "close") {
            this.cancelExecution(id);
          } else if (event.kind === "available" && !this.tasks.has(id)) {
            const controller = new AbortController();
            const executionSignal = AbortSignal.any([signal, controller.signal]);
            const { claim, ...io } = browserExecutionChannel(pair, id, executionSignal);
            let admitted = false;
            const done = claim()
              .then(admission => {
                admitted = true;
                return this.native.run(id, admission, io, executionSignal, proxyRules);
              })
              .catch(error => {
                if (!controller.signal.aborted) this.diagnostics?.record("browser_execution_unavailable", {
                  phase: admitted ? "execution" : "claim",
                  category: error instanceof ServiceError ? error.detail.code : "unavailable",
                  status: typeof error?.status === "number" ? error.status : 0,
                });
              });
            this.tasks.set(id, { controller, done });
            void done.finally(() => this.tasks.delete(id));
          }
        }
      }
    } finally {
      response.destroy();
    }
    if (!signal.aborted)
      throw failure("connection_failed", "Browser host control connection ended.", { retryable: true });
  }
  private cancelExecutions() {
    for (const id of this.tasks.keys()) this.cancelExecution(id);
  }
  private cancelExecution(id: string) {
    this.native.cancel(id);
    this.tasks.get(id)?.controller.abort();
  }
  shutdown() {
    this.stop.abort();
    this.pairing = undefined;
    this.cancelExecutions();
    const network = this.network;
    const listener = this.listener;
    const recovery = this.recovery;
    this.network = undefined;
    this.listener = undefined;
    this.recovery = undefined;
    const pending = Array.from(this.tasks.values(), task => task.done);
    this.draining = Promise.allSettled([this.draining, listener, recovery, ...pending]).then(async () => {
      this.native.reset();
      await network?.close();
    });
    return this.draining;
  }
}
