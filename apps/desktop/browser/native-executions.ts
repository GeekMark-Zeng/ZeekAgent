import { app, session } from "electron";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { basename, join } from "node:path";
import type { DiagnosticLog } from "../main/diagnostics";
import type { StudioWindow } from "../main/window";
import type { BrowserVerificationIO, ClaimedVerification } from "./execution-channel";
import { snapshotSite } from "./snapshot-site";
import { placeBrowserSurface } from "./surface-layout";
import type { BrowserRectangle } from "../../../contracts/ipc/tab-contract";
import { BrowserPreparationError, prepareVerificationSurface, type VerificationSurface } from "./verification-surface";
import { onBrowserLayoutInvalidated, returnBrowserFocus } from "./window-lifecycle";

interface Execution extends VerificationSurface {
  id: string;
  owner: ClaimedVerification["owner"];
  entry: string;
  step: string;
  closed: boolean;
  closePageAccess: () => void;
  control: "automatic" | "requested" | "manual";
  finishInspection?: () => void;
}

class ManualInspectionEnded extends Error {}

export class NativeBrowserExecutions {
  private executions = new Map<string, Execution>();
  private selected?: string;
  private rectangle?: BrowserRectangle;
  private offset = { x: 0, y: 0 };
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
    private notify: () => void,
    private diagnostics?: DiagnosticLog,
  ) {
    onBrowserLayoutInvalidated(window, () => {
      const foreground = this.selected && this.executions.get(this.selected);
      if (foreground && !window.isDestroyed()) this.display(foreground.owner.session_id, foreground.id);
    });
  }

  state() {
    return {
      screenshots: [...this.screenshots.values()],
      executions: [...this.executions.values()]
        .filter((e) => !e.closed)
        .map((e) => ({
          id: e.id,
          session_id: e.owner.session_id,
          run_id: e.owner.run_id,
          generation: e.owner.generation,
          step: e.step,
          control: e.control,
          viewport: e.viewport,
          entry_path: e.entry,
          url: e.view.webContents.getURL(),
          title: e.view.webContents.getTitle(),
        })),
    };
  }
  async run(
    id: string,
    claimed: ClaimedVerification,
    channel: BrowserVerificationIO,
    signal: AbortSignal,
    proxyRules: string,
  ) {
    if (signal.aborted) return;
    let readinessSubmitted = false;
    const fail = async (error: unknown) => {
      if (signal.aborted || error instanceof ManualInspectionEnded) return;
      let message = error instanceof Error ? error.message : String(error);
      if (!readinessSubmitted && !(error instanceof BrowserPreparationError))
        message = "Could not prepare the Chromium verification controller.";
      try {
        await channel.report("fatal", {
          error: message,
          ...(!readinessSubmitted && { phase: "preparation" }),
        });
      } catch (failure) {
        // Closing a claimed job may acknowledge its terminal report by withdrawing the lease.
        if (!signal.aborted && (failure as { status?: number }).status !== 409)
          this.diagnostics?.record("browser_failure_receipt_unavailable");
      }
    };
    let allows: (url: string) => boolean = url => url === "about:blank";
    let surface: VerificationSurface;
    try {
      surface = await prepareVerificationSurface(
        this.window, this.scratch, proxyRules, url => allows(url), signal,
      );
    } catch (error) {
      await fail(error);
      return;
    }
    if (signal.aborted) {
      await surface.dispose();
      return;
    }
    const execution: Execution = {
      ...surface, id, owner: claimed.owner, entry: claimed.scenario.entry_path,
      step: "", closed: false, control: "automatic", closePageAccess: channel.closePageAccess,
    };
    this.executions.set(id, execution);
    const { session: ses, view, downloads, output } = surface;
    let lostSurface: Error | undefined;
    let lossReceipt: Promise<void> | undefined;
    const retireSurface = (reason: string) => {
      if (execution.closed || signal.aborted) return;
      lostSurface = readinessSubmitted
        ? new Error(`${reason}; reconcile saved progress.`)
        : new BrowserPreparationError(`Could not prepare browser verification. ${reason}.`);
      this.close(execution);
      lossReceipt = fail(lostSurface);
    };
    const requireSurface = () => {
      signal.throwIfAborted();
      if (lostSurface) throw lostSurface;
    };
    const report: BrowserVerificationIO["report"] = async (kind, payload) => {
      requireSurface();
      // Receiving readiness can start the adopted application before its acknowledgement reaches Studio.
      if (kind === "ready") readinessSubmitted = true;
      const receipt = await channel.report(kind, payload);
      // A durable receipt can return after either native view has disappeared.
      requireSurface();
      return receipt;
    };
    let connection: any;
    let site: Awaited<ReturnType<typeof snapshotSite>> | undefined;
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
      for (const [member, name] of [[view, "page"], [surface.shield, "input shield"]] as const) {
        const page = member.webContents;
        if (!page || page.isDestroyed() || page.isCrashed()) {
          retireSurface(`Chromium ${name} is unavailable`);
          break;
        }
        page.once("destroyed", () => retireSurface(`Chromium ${name} closed`));
        page.once("render-process-gone", (_event, details) =>
          retireSurface(`Chromium ${name} exited (${details.reason})`));
      }
      requireSurface();
      const require = createRequire(join(this.root, "package.json"));
      const preview = require("./preview.cjs");
      site = await snapshotSite(
        ses,
        claimed.scenario.entry_mode || "preview",
        output,
        claimed.scenario.entry_path,
        (url, method) => preview.resource(url, method, channel.resource),
        claimed.scenario.service
          ? {
              mount: claimed.scenario.service.mount,
              exchange: async (request) => {
                const response = await channel.application({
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
      requireSurface();
      allows = site.allows;
      connection = await require("./electron.cjs").connect({
        chromium: require("playwright-core").chromium,
        contents: view.webContents,
        touch: claimed.scenario.calls?.some((call) => call.tool === "browser_tap"),
        onStage: (stage: string) => {
          execution.step = stage;
          this.notify();
        },
      });
      requireSurface();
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
        tap: connection.tap,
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
            if (this.selected === id) this.arrange(execution);
          }
          execution.step = payload.tool || payload.step?.tool || "";
          this.notify();
          if (kind === "step")
            for (const file of payload.step.files) await uploadFile(file);
          const acknowledged = await report(kind, payload);
          if (acknowledged.assertion_error) return acknowledged;
          if (kind === "step" && execution.control === "requested") {
            await report("takeover", { index: payload.index });
            signal.throwIfAborted();
            if (execution.closed) throw new ManualInspectionEnded();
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
      if (lossReceipt) await lossReceipt;
      else await fail(error);
    } finally {
      // Retire access before waiting for asynchronous CDP and snapshot cleanup.
      allows = () => false;
      this.close(execution);
      this.executions.delete(id);
      this.notify();
      try {
        await connection?.close().catch(() => {});
        await site?.close();
      } finally {
        await surface.dispose();
      }
    }
  }
  private close(execution: Execution) {
    if (execution.closed) return;
    execution.closed = true;
    execution.closePageAccess();
    if (this.selected === execution.id) {
      returnBrowserFocus(this.window, execution.view, execution.shield);
      this.selected = undefined;
      this.rectangle = undefined;
    }
    execution.finishInspection?.();
    execution.closePage();
    this.notify();
  }
  display(
    sessionId: string,
    id: string | null,
    rectangle?: BrowserRectangle,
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
    const previous = this.selected ? this.executions.get(this.selected) : undefined;
    const placement = rectangle && id ? placeBrowserSurface(this.window, rectangle) : undefined;
    if (id && rectangle && !placement) {
      if (previous?.id === id) this.display(sessionId, id);
      throw new Error("Browser preview exceeds its owning window.");
    }
    this.selected = placement && id ? id : undefined;
    this.rectangle = placement?.bounds;
    if (placement) {
      this.offset = {
        x: Math.round(offset.x * placement.zoom),
        y: Math.round(offset.y * placement.zoom),
      };
    }
    if (previous && previous.id !== this.selected) {
      returnBrowserFocus(this.window, previous.view, previous.shield);
      this.arrange(previous);
    }
    const selected = this.selected ? this.executions.get(this.selected) : undefined;
    if (selected) this.arrange(selected);
  }

  private arrange(execution: Execution) {
    if (execution.closed) return;
    const root = this.window.contentView;
    const rectangle = execution.id === this.selected ? this.rectangle : undefined;
    const viewport = execution.viewport;
    if (rectangle) {
      execution.clip.setBounds(rectangle);
      execution.view.setBounds({
        ...viewport,
        x: -Math.min(this.offset.x, Math.max(0, viewport.width - rectangle.width)),
        y: -Math.min(this.offset.y, Math.max(0, viewport.height - rectangle.height)),
      });
      execution.shield.setBounds({ x: 0, y: 0, width: rectangle.width, height: rectangle.height });
      execution.shield.setVisible(execution.control !== "manual");
      if (root.children.at(-1) !== execution.clip) root.addChildView(execution.clip);
    } else {
      root.addChildView(execution.clip, 0);
      execution.clip.setBounds({ x: 0, y: 0, ...viewport });
      execution.view.setBounds({ x: 0, y: 0, ...viewport });
      execution.shield.setVisible(false);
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
  cancel(id: string) {
    const execution = this.executions.get(id);
    if (execution) this.close(execution);
  }

  reset() {
    this.executions.clear();
    this.screenshots.clear();
  }
}
