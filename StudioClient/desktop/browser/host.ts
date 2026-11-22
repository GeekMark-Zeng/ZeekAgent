import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { join } from "node:path";
import type { DiagnosticLog } from "../main/diagnostics";
import type { StudioWindow } from "../main/window";
import type { CoreClient } from "../transport/http";
import { SseDecoder } from "../transport/sse";
import type { BrowserDisplay } from "./contract";
import { browserExecutionChannel, pairBrowser, type BrowserPairing } from "./execution-channel";
import { NativeBrowserExecutions } from "./native-executions";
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
  "electron-dialogs.cjs",
  "dialogs.cjs",
  "file-selection.cjs",
];

export class BrowserHost {
  private pairing?: BrowserPairing;
  private stop = new AbortController();
  private tasks = new Map<string, { controller: AbortController; done: Promise<void> }>();
  private readonly native: NativeBrowserExecutions;
  private error = "";
  private network?: Awaited<ReturnType<typeof denyNetwork>>;

  constructor(
    private window: StudioWindow,
    private root: string,
    scratch: string,
    private diagnostics?: DiagnosticLog,
  ) {
    this.native = new NativeBrowserExecutions(window, root, scratch, () => this.notify(), diagnostics);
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
    this.native.display(sessionId, id, rectangle, offset);
  }

  control(sessionId: string, id: string, finish: boolean) {
    this.native.control(sessionId, id, finish);
  }

  async attach(client: CoreClient, key: string | null) {
    await this.shutdown();
    this.stop = new AbortController();
    this.error = "";
    if (!key) {
      this.notify();
      return;
    }
    this.network = await denyNetwork();
    const digest = createHash("sha256");
    for (const name of assets)
      digest.update(name + "\0").update(await readFile(join(this.root, name)));
    const loaded = createRequire(join(this.root, "package.json"));
    this.pairing = await pairBrowser(client, key, {
      protocol: 1,
      electron: process.versions.electron,
      chromium: process.versions.chrome,
      sdk: loaded("playwright-core/package.json").version,
      assets: digest.digest("hex"),
      host: createHash("sha256")
        .update(await readFile(__filename))
        .digest("hex"),
    }, this.stop.signal);
    this.notify();
    const scope = this.stop;
    void this.listen(this.pairing, this.network.rules, scope.signal).catch((error) => {
      if (scope !== this.stop || scope.signal.aborted) return;
      this.error = String(error.message);
      this.pairing = undefined;
      scope.abort();
      this.cancelExecutions();
      this.notify();
    });
  }
  async unavailable(error: unknown) {
    await this.shutdown();
    this.error =
      error instanceof Error
        ? error.message
        : "Browser host initialization failed.";
    this.notify();
  }
  private async listen(pair: BrowserPairing, proxyRules: string, signal: AbortSignal) {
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
    if (response.statusCode !== 200)
      throw new Error("Browser host event stream was rejected.");
    const decoder = new SseDecoder();
    for await (const chunk of response)
      for (const frame of decoder.push(chunk)) {
        if (signal.aborted) return;
        const event = JSON.parse(frame.data);
        const id: string = event.execution_id;
        if (event.kind === "close") {
          this.cancelExecution(id);
        } else if (event.kind === "available" && !this.tasks.has(id)) {
          const controller = new AbortController();
          const executionSignal = AbortSignal.any([signal, controller.signal]);
          const { claim, resource, application, report } = browserExecutionChannel(pair, id, executionSignal);
          const io = { resource, application, report };
          const done = claim()
            .then(admission => this.native.run(id, admission, io, executionSignal, proxyRules))
            .catch(() => {
              if (!controller.signal.aborted) this.diagnostics?.record("browser_execution_unavailable");
            });
          this.tasks.set(id, { controller, done });
          void done.finally(() => this.tasks.delete(id));
        }
      }
    if (!signal.aborted) throw new Error("Browser host control connection ended.");
  }
  private cancelExecutions() {
    for (const id of this.tasks.keys()) this.cancelExecution(id);
  }
  private cancelExecution(id: string) {
    this.native.cancel(id);
    this.tasks.get(id)?.controller.abort();
  }
  async shutdown() {
    this.stop.abort();
    this.pairing = undefined;
    this.cancelExecutions();
    await Promise.allSettled(Array.from(this.tasks.values(), task => task.done));
    this.native.reset();
    await this.network?.close();
    this.network = undefined;
  }
}
