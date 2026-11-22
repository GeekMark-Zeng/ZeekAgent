import { app, View, WebContentsView, session } from "electron";
import { createRequire } from "node:module";
import { createHash, randomUUID } from "node:crypto";
import { readFile, mkdir, mkdtemp, rm } from "node:fs/promises";
import { join, basename, resolve, relative, isAbsolute } from "node:path";
import type { StudioWindow } from "../main/window";
import { CoreClient } from "../transport/http";
import { SseDecoder } from "../transport/sse";
import { denyNetwork } from "./network";
import { snapshotSite } from "./snapshot-site";
import { ControlledDownloads } from "./downloads";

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
const shieldUrl =
  "data:text/html,<html style='background:transparent'>" +
  "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none';style-src 'unsafe-inline'\"></html>";
interface Execution {
  id: string;
  owner: { session_id: string; run_id: string };
  entry: string;
  view: WebContentsView;
  shield: WebContentsView;
  clip: View;
  step: string;
  sequence: number;
  closed: boolean;
  control: "automatic" | "requested" | "manual";
  finishInspection?: () => void;
  viewport: { width: number; height: number };
}

class ManualInspectionEnded extends Error {}

export class BrowserHost {
  private client?: CoreClient;
  private key = "";
  private epoch = "";
  private stop = new AbortController();
  private executions = new Map<string, Execution>();
  private tasks = new Set<Promise<void>>();
  private selected?: string;
  private rectangle?: { x: number; y: number; width: number; height: number };
  private offset = { x: 0, y: 0 };
  private error = "";
  private network?: Awaited<ReturnType<typeof denyNetwork>>;
  private screenshots = new Map<
    string,
    {
      session_id: string;
      run_id: string;
      artifact_id: string;
      execution_id: string;
    }
  >();
  constructor(
    private window: StudioWindow,
    private root: string,
    private scratch: string,
  ) {}

  private notify() {
    if (!this.window.studioContents.isDestroyed())
      this.window.studioContents.send("studio:browser-state", this.state());
  }
  state() {
    return {
      available: !!this.epoch,
      error: this.error,
      screenshots: [...this.screenshots.values()],
      executions: [...this.executions.values()]
        .filter((e) => !e.closed)
        .map((e) => ({
          id: e.id,
          session_id: e.owner.session_id,
          run_id: e.owner.run_id,
          step: e.step,
          control: e.control,
          viewport: e.viewport,
          entry_path: e.entry,
          url: e.view.webContents.getURL(),
          title: e.view.webContents.getTitle(),
        })),
    };
  }
  async attach(client: CoreClient, key: string | null) {
    await this.shutdown();
    this.stop = new AbortController();
    this.client = client;
    this.key = key || "";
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
    const registered = await this.post("/browser-hosts/register", {
      protocol: 1,
      electron: process.versions.electron,
      chromium: process.versions.chrome,
      sdk: loaded("playwright-core/package.json").version,
      assets: digest.digest("hex"),
      host: createHash("sha256")
        .update(await readFile(__filename))
        .digest("hex"),
    });
    this.epoch = registered.epoch;
    this.notify();
    void this.listen().catch((error) => {
      if (!this.stop.signal.aborted) {
        this.error = String(error.message);
        this.epoch = "";
        this.stop.abort();
        this.notify();
      }
      for (const execution of this.executions.values()) this.close(execution);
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
  private async bytes(path: string, body?: unknown): Promise<Buffer> {
    if (!this.client) throw new Error("Browser host is disconnected.");
    const response = await this.client.open(
      new URL("/api/v1" + path, this.client.endpoint),
      {
        method: body === undefined ? "GET" : "POST",
        signal: this.stop.signal,
        headers: {
          "x-zeek-browser-key": this.key,
          "x-zeek-browser-epoch": this.epoch,
          ...(body === undefined ? {} : { "content-type": "application/json" }),
        },
        ...(body === undefined
          ? {}
          : { body: Buffer.from(JSON.stringify(body)) }),
      },
    );
    const chunks: Buffer[] = [];
    let size = 0;
    for await (const chunk of response) {
      size += chunk.length;
      if (size > 24 * 1024 * 1024) {
        response.destroy();
        throw new Error("Browser response exceeds its byte boundary.");
      }
      chunks.push(Buffer.from(chunk));
    }
    const result = Buffer.concat(chunks);
    if ((response.statusCode || 500) >= 300)
      throw Object.assign(
        new Error(
          "Browser control rejected: " + result.toString().slice(0, 800),
        ),
        { status: response.statusCode },
      );
    return result;
  }
  private async post(path: string, body: unknown): Promise<any> {
    return JSON.parse((await this.bytes(path, body)).toString());
  }
  private async listen() {
    const response = await this.client!.open(
      new URL(
        `/api/v1/browser-hosts/${this.epoch}/events`,
        this.client!.endpoint,
      ),
      {
        signal: this.stop.signal,
        readTimeout: 15000,
        lane: "stream",
        headers: {
          "x-zeek-browser-key": this.key,
          "x-zeek-browser-epoch": this.epoch,
        },
      },
    );
    if (response.statusCode !== 200)
      throw new Error("Browser host event stream was rejected.");
    const decoder = new SseDecoder();
    for await (const chunk of response)
      for (const frame of decoder.push(chunk)) {
        const event = JSON.parse(frame.data);
        if (event.kind === "close") {
          const execution = this.executions.get(event.execution_id);
          if (execution) this.close(execution);
        } else if (event.kind === "available") {
          const task = this.execute(event.execution_id).catch((error) => {
            this.error = error.message;
            this.notify();
          });
          this.tasks.add(task);
          void task.finally(() => this.tasks.delete(task));
        }
      }
    if (!this.stop.signal.aborted)
      throw new Error("Browser host control connection ended.");
  }
  private async execute(id: string) {
    const claimed = await this.post(`/browser-hosts/${this.epoch}/claims`, {
      execution_id: id,
    });
    const readResource = (path: string) =>
      this.bytes(
        `/browser-executions/${id}/resources?path=${encodeURIComponent(path)}`,
      );
    const require = createRequire(join(this.root, "package.json"));
    const preview = require("./preview.cjs");
    let allows: (url: string) => boolean = (url) => url === "about:blank";
    const ses = session.fromPartition("browser-" + randomUUID());
    await ses.setProxy({
      mode: "fixed_servers",
      proxyRules: this.network!.rules,
      proxyBypassRules: "<-loopback>",
    });
    ses.setPermissionRequestHandler((_w, _p, callback) => callback(false));
    ses.setPermissionCheckHandler(() => false);
    const denyDownload = (event: Electron.Event) => event.preventDefault();
    ses.on("will-download", denyDownload);
    ses.webRequest.onBeforeRequest((details, callback) =>
      callback({
        cancel: !allows(details.url),
      }),
    );
    const view = new WebContentsView({
      webPreferences: {
        session: ses,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        nodeIntegrationInSubFrames: false,
        nodeIntegrationInWorker: false,
        webviewTag: false,
        webSecurity: true,
        allowRunningInsecureContent: false,
        backgroundThrottling: false,
        devTools: false,
      },
    });
    view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    view.webContents.setWebRTCIPHandlingPolicy("disable_non_proxied_udp");
    view.webContents.on("will-navigate", (event, url) => {
      if (!allows(url)) event.preventDefault();
    });
    // A separate transparent native view owns physical input while CDP controls the tested page beneath it.
    const shieldSession = session.fromPartition(
      "zeek-browser-input-shield-v1",
      { cache: false },
    );
    shieldSession.setPermissionRequestHandler((_w, _p, callback) =>
      callback(false),
    );
    shieldSession.setPermissionCheckHandler(() => false);
    shieldSession.webRequest.onBeforeRequest((details, callback) =>
      callback({ cancel: details.url !== shieldUrl }),
    );
    const shield = new WebContentsView({
      webPreferences: {
        session: shieldSession,
        sandbox: true,
        nodeIntegration: false,
        contextIsolation: true,
        devTools: false,
      },
    });
    shield.setBackgroundColor("#00000000");
    await shield.webContents.loadURL(shieldUrl);
    shield.webContents.on("before-input-event", (event) =>
      event.preventDefault(),
    );
    shield.webContents.on("before-mouse-event", (event) =>
      event.preventDefault(),
    );
    const execution: Execution = {
      id,
      owner: claimed.owner,
      entry: claimed.scenario.entry_path,
      view,
      shield,
      clip: new View(),
      step: "",
      sequence: 0,
      closed: false,
      control: "automatic",
      viewport: { width: 1280, height: 720 },
    };
    this.executions.set(id, execution);
    execution.clip.setBorderRadius(8);
    execution.clip.addChildView(view);
    execution.clip.addChildView(shield);
    this.window.contentView.addChildView(execution.clip, 0);
    execution.clip.setBounds({ x: 0, y: 0, width: 1280, height: 720 });
    // Keep the live surface beneath Studio in background mode. A never-shown
    // hidden view has no frames for Playwright's normal stability checks.
    view.setBounds({ x: 0, y: 0, width: 1280, height: 720 });
    shield.setVisible(false);
    await mkdir(this.scratch, { recursive: true });
    const output = await mkdtemp(join(this.scratch, "execution-"));
    ses.removeListener("will-download", denyDownload);
    const downloads = new ControlledDownloads(ses, view.webContents, output);
    let connection: any;
    let site: Awaited<ReturnType<typeof snapshotSite>> | undefined;
    const report = async (kind: string, payload: unknown) => {
      const envelope = {
        sequence: ++execution.sequence,
        kind,
        payload,
      };
      // Only re-send the identical result identity. Never retry a page action or claim.
      for (let attempt = 0; ; attempt++) {
        try {
          const result = await this.post(
            `/browser-executions/${id}/reports`,
            envelope,
          );
          if (!result.continue)
            throw Object.assign(
              new Error("Browser execution permission was withdrawn."),
              { status: 409 },
            );
          return result;
        } catch (error) {
          const status = (error as { status?: number }).status || 0;
          if (
            attempt >= 2 ||
            this.stop.signal.aborted ||
            (status >= 400 && status < 500)
          )
            throw error;
          await new Promise((resolve) =>
            setTimeout(resolve, 150 * (attempt + 1)),
          );
        }
      }
    };
    const uploadFile = async (file: {
      filename: string;
      kind: string;
      media_type: string;
    }) => {
      if (basename(file.filename) !== file.filename)
        throw new Error("Invalid browser output filename.");
      const data = await readFile(join(output, file.filename));
      if (data.length > 16 * 1024 * 1024)
        throw new Error("Browser artifact exceeds its byte boundary.");
      const digest = createHash("sha256").update(data).digest("hex");
      for (
        let offset = 0;
        offset < Math.max(1, data.length);
        offset += 512 * 1024
      ) {
        const chunk = data.subarray(offset, offset + 512 * 1024);
        const result = await report("artifact", {
          name: file.filename,
          kind: file.kind,
          media_type: file.media_type,
          data: chunk.toString("base64"),
          digest,
          offset,
          final: offset + chunk.length === data.length,
        });
        if (file.kind === "image" && result.artifact?.artifact_id) {
          this.screenshots.delete(execution.id);
          this.screenshots.set(execution.id, {
            session_id: execution.owner.session_id,
            run_id: execution.owner.run_id,
            artifact_id: result.artifact.artifact_id,
            execution_id: execution.id,
          });
          if (this.screenshots.size > 16)
            this.screenshots.delete(this.screenshots.keys().next().value!);
          this.notify();
        }
      }
    };
    try {
      site = await snapshotSite(
        ses,
        claimed.scenario.entry_mode || "preview",
        output,
        claimed.scenario.entry_path,
        (url, method) => preview.resource(url, method, readResource),
        claimed.scenario.service
          ? {
              mount: claimed.scenario.service.mount,
              exchange: async (request) => {
                const response = await this.post(`/browser-executions/${id}/application`, {
                  id: request.id,
                  method: request.method,
                  path: request.path,
                  port: request.port,
                  content_type: request.contentType,
                  body: Buffer.from(request.body).toString("base64"),
                });
                return {
                  status: response.status,
                  headers: {
                    "Content-Type": response.content_type,
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    ...(response.location && { Location: response.location }),
                  },
                  body: Buffer.from(response.body, "base64"),
                };
              },
            }
          : undefined,
      );
      allows = site.allows;
      connection = await require("./electron.cjs").connect({
        chromium: require("playwright-core").chromium,
        contents: view.webContents,
        onStage: (stage: string) => {
          execution.step = stage;
          this.notify();
        },
      });
      view.webContents.once("render-process-gone", (_event, details) => {
        if (execution.closed) return;
        void report("fatal", {
          error: `Chromium renderer exited (${details.reason}); reconcile saved progress.`,
        }).catch(() => {});
        this.close(execution);
      });
      const renderer = app
        .getAppMetrics()
        .find((metric) => metric.pid === view.webContents.getOSProcessId());
      const realm = await connection.page.evaluate(
        "({node:typeof globalThis.process, require:typeof globalThis.require})",
      );
      // Preview panel resizing must not change the scenario's initial viewport.
      await connection.page.setViewportSize({ width: 1280, height: 720 });
      await report("ready", {
        security: {
          renderer_sandbox: renderer?.sandboxed === true,
          node_integration_disabled:
            realm.node === "undefined" && realm.require === "undefined",
          isolated_session: ses !== session.defaultSession,
        },
      });
      await connection.page
        .context()
        .routeWebSocket("**/*", (socket: { close(): void }) => socket.close());
      await require("./scenario-runner.cjs").runScenario({
        page: connection.page,
        scenario: claimed.scenario,
        output,
        entryUrl: site.entryUrl,
        download: (click: () => Promise<unknown>, index: number) =>
          downloads.capture(click, index),
        upload: (
          setFiles: (file: {
            name: string;
            mimeType: string;
            buffer: Buffer;
          }) => Promise<unknown>,
          step: number,
          fixture?: unknown,
        ) => downloads.upload(setFiles, step, fixture),
        checkpoint: async (kind: string, payload: any) => {
          if (kind === "step") {
            execution.viewport =
              connection.page.viewportSize() || execution.viewport;
            if (this.selected === id && this.rectangle)
              this.display(
                execution.owner.session_id,
                id,
                this.rectangle,
                this.offset,
              );
          }
          execution.step = payload.tool || payload.step?.tool || "";
          this.notify();
          if (kind === "step")
            for (const file of payload.step.files) await uploadFile(file);
          const acknowledged = await report(kind, payload);
          if (acknowledged.assertion_error) return acknowledged;
          if (kind === "step" && execution.control === "requested") {
            await report("takeover", { index: payload.index });
            execution.control = "manual";
            execution.shield.setVisible(false);
            this.notify();
            await new Promise<void>((resolve) => {
              execution.finishInspection = resolve;
            });
            if (!execution.closed) await report("intervened", {});
            throw new ManualInspectionEnded();
          }
        },
      });
      for (const filename of [
        "console-messages.jsonl",
        "network-requests.jsonl",
      ])
        await uploadFile({ filename, kind: "log", media_type: "text/plain" });
      await connection.close();
      connection = undefined;
      this.close(execution);
      await report("done", {});
    } catch (error) {
      if (error instanceof ManualInspectionEnded) return;
      if (!this.stop.signal.aborted)
        await report("fatal", {
          error: error instanceof Error ? error.message : String(error),
        }).catch(() => {});
      throw error;
    } finally {
      ses.webRequest.onBeforeRequest((_details, reply) => reply({ cancel: true }));
      downloads.dispose();
      await connection?.close().catch(() => {});
      this.close(execution);
      this.executions.delete(id);
      this.notify();
      const cleanupErrors: unknown[] = [];
      for (const release of [
        () => site?.close(),
        () => ses.closeAllConnections(),
        () => ses.clearStorageData(),
        () => ses.clearCache(),
      ]) {
        try {
          await release();
        } catch (error) {
          cleanupErrors.push(error);
        }
      }
      const owned = relative(resolve(this.scratch), resolve(output));
      if (!owned || owned.startsWith("..") || isAbsolute(owned))
        throw new Error("Browser scratch ownership changed.");
      await rm(output, { recursive: true, force: true });
      if (cleanupErrors.length) throw new AggregateError(cleanupErrors, "Browser cleanup was incomplete.");
    }
  }
  private close(execution: Execution) {
    if (execution.closed) return;
    execution.closed = true;
    if (this.selected === execution.id) {
      this.selected = undefined;
      this.rectangle = undefined;
    }
    execution.finishInspection?.();
    for (const view of [execution.shield, execution.view]) {
      execution.clip.removeChildView(view);
      if (!view.webContents.isDestroyed())
        view.webContents.close({ waitForBeforeUnload: false });
    }
    if (!this.window.isDestroyed())
      this.window.contentView.removeChildView(execution.clip);
    this.notify();
  }
  display(
    sessionId: string,
    id: string | null,
    rectangle?: {
      x: number;
      y: number;
      width: number;
      height: number;
    },
    offset = { x: 0, y: 0 },
  ) {
    if (id && !rectangle && !this.executions.has(id)) return;
    if (id && this.executions.get(id)?.owner.session_id !== sessionId)
      throw new Error("Browser preview owner mismatch.");
    if (id && !rectangle) {
      if (this.selected !== id) return;
      id = null;
    }
    if (
      !id &&
      this.selected &&
      this.executions.get(this.selected)?.owner.session_id !== sessionId
    )
      return;
    if (rectangle) {
      const [width, height] = this.window.getContentSize();
      if (
        rectangle.x + rectangle.width > width ||
        rectangle.y + rectangle.height > height
      )
        throw new Error("Browser preview exceeds its owning window.");
    }
    this.selected = id || undefined;
    this.rectangle = rectangle;
    this.offset = offset;
    for (const execution of this.executions.values()) {
      if (execution.closed) continue;
      const visible =
        execution.id === this.selected && !!rectangle && !execution.closed;
      if (visible) {
        const viewport = execution.viewport;
        this.window.contentView.addChildView(execution.clip);
        execution.clip.setBounds(rectangle!);
        execution.view.setBounds({
          ...viewport,
          x: -Math.min(
            offset.x,
            Math.max(0, viewport.width - rectangle!.width),
          ),
          y: -Math.min(
            offset.y,
            Math.max(0, viewport.height - rectangle!.height),
          ),
        });
        execution.shield.setBounds({
          x: 0,
          y: 0,
          width: rectangle!.width,
          height: rectangle!.height,
        });
      } else {
        execution.clip.setBounds({ x: 0, y: 0, ...execution.viewport });
        execution.view.setBounds({ x: 0, y: 0, ...execution.viewport });
        this.window.contentView.addChildView(execution.clip, 0);
      }
      execution.shield.setVisible(visible);
      if (execution.control === "manual") execution.shield.setVisible(false);
    }
  }
  control(sessionId: string, id: string, finish: boolean) {
    const execution = this.executions.get(id);
    if (
      !execution ||
      execution.closed ||
      execution.owner.session_id !== sessionId
    )
      throw new Error("Browser inspection owner mismatch.");
    if (finish) {
      if (execution.control !== "manual")
        throw new Error("The page is not under manual inspection.");
      execution.finishInspection?.();
    } else {
      if (this.selected !== id || execution.control !== "automatic")
        throw new Error(
          "Show the preview before requesting manual inspection.",
        );
      execution.control = "requested";
      this.notify();
    }
  }
  async shutdown() {
    this.stop.abort();
    this.epoch = "";
    for (const execution of this.executions.values()) this.close(execution);
    await Promise.allSettled([...this.tasks]);
    this.executions.clear();
    this.screenshots.clear();
    await this.network?.close();
    this.network = undefined;
  }
}
