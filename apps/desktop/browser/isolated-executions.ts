import type { DiagnosticLog } from "../main/diagnostics";
import type { StudioWindow } from "../main/window";
import type { BrowserState } from "../../../contracts/ipc/browser";
import type { BrowserVerificationIO, ClaimedVerification } from "./execution-channel";
import { placeBrowserSurface } from "./surface-layout";
import type { BrowserRectangle } from "../../../contracts/ipc/tab-contract";
import { onBrowserLayoutInvalidated, returnBrowserFocus } from "./window-lifecycle";
import { launchBrowserWorker, type BrowserWorkerRuntime, type OwnedBrowserWorker } from "./worker-process";
import { BrowserWorkerScratch } from "./worker-scratch";
import type { WorkerPlacement } from "./worker";

type Page = BrowserState["executions"][number];
type Screenshot = NonNullable<BrowserState["screenshots"]>[number];
interface Execution {
  id: string;
  owner: ClaimedVerification["owner"];
  io: BrowserVerificationIO;
  worker?: OwnedBrowserWorker;
  page?: Page;
  dispatched: boolean;
  readySubmitted: boolean;
  retired: boolean;
  terminal?: Promise<unknown>;
}
interface Selection {
  execution: Execution;
  rectangle: BrowserRectangle;
  offset: { x: number; y: number };
}

/** Studio keeps the paired service channel. Each native partition lives and dies in its own Windows job. */
export class IsolatedBrowserExecutions {
  private executions = new Map<string, Execution>();
  private screenshots = new Map<string, Screenshot>();
  private selected?: Selection;
  private shown?: Execution;
  private presentation: Promise<void> = Promise.resolve();
  private scratch: BrowserWorkerScratch;

  constructor(
    private window: StudioWindow,
    private runtime: BrowserWorkerRuntime,
    scratch: string,
    private notify: () => void,
    private diagnostics?: DiagnosticLog,
  ) {
    this.scratch = new BrowserWorkerScratch(scratch);
    const hide = () => { void this.select(undefined).catch(() => {}); };
    onBrowserLayoutInvalidated(window, hide);
    window.on("hide", hide);
    window.on("minimize", hide);
    window.on("move", () => {
      if (this.selected) void this.select({ ...this.selected }).catch(() => {});
    });
  }

  async recover(signal: AbortSignal, legacy?: string) {
    const deferred = () => this.diagnostics?.record("browser_profile_recovery_deferred");
    await this.scratch.recover(deferred, signal).catch(deferred);
    if (legacy && !signal.aborted)
      await new BrowserWorkerScratch(legacy).recover(deferred, signal).catch(deferred);
  }

  state() {
    return {
      executions: [...this.executions.values()].flatMap(entry => entry.page ? [entry.page] : []),
      screenshots: [...this.screenshots.values()],
    };
  }

  async run(
    id: string, claimed: ClaimedVerification, io: BrowserVerificationIO, signal: AbortSignal, proxyRules: string,
  ) {
    if (signal.aborted) return;
    const entry: Execution = { id, owner: claimed.owner, io, dispatched: false, readySubmitted: false, retired: false };
    this.executions.set(id, entry);
    let allocation: Awaited<ReturnType<BrowserWorkerScratch["create"]>> | undefined;
    const cancel = () => this.retire(entry);
    signal.addEventListener("abort", cancel, { once: true });
    try {
      allocation = await this.scratch.create();
      signal.throwIfAborted();
      const worker = await launchBrowserWorker(this.runtime, this.window, allocation.profile,
        (method, value) => this.request(entry, method, value),
        (name, value) => this.update(entry, name, value),
        () => this.retire(entry),
      );
      entry.worker = worker;
      if (signal.aborted) worker.stop();
      const pipe = await worker.ready;
      signal.throwIfAborted();
      entry.dispatched = true;
      await pipe.call("run", { id, claimed, proxyRules });
      if (!entry.terminal && !signal.aborted) throw new Error("Browser worker ended without a terminal receipt.");
    } catch (error) {
      if (!signal.aborted) this.diagnostics?.record("browser_worker_interrupted", {
        phase: entry.readySubmitted ? "execution" : "preparation",
        category: error instanceof Error ? error.name : "worker_unavailable",
      });
      this.retire(entry);
      if (!signal.aborted && !entry.terminal) {
        entry.terminal = io.report("fatal", entry.readySubmitted
          ? { error: "Chromium verification process exited; reconcile saved progress." }
          : { phase: "preparation", error: "Could not prepare the isolated Chromium verification process." });
      }
      await entry.terminal?.catch(() => {});
    } finally {
      signal.removeEventListener("abort", cancel);
      this.retire(entry);
      await entry.worker?.closed;
      this.executions.delete(id);
      await allocation?.dispose();
    }
  }

  private async request(entry: Execution, method: string, value: unknown) {
    if (!entry.dispatched || entry.retired) throw new Error("The original browser execution is unavailable.");
    const { io } = entry;
    if (method === "resource" && typeof value === "string") return (await io.resource(value)).toString("base64");
    if (method === "application") return io.application(value);
    if (method !== "report") throw new Error("Unsupported isolated browser request.");
    const { kind, payload } = value as { kind: string; payload: Record<string, unknown> };
    if (entry.terminal) throw new Error("Browser execution already has a terminal report.");
    if (kind === "ready") entry.readySubmitted = true;
    const receipt = io.report(kind, payload);
    if (kind === "done" || kind === "fatal" || kind === "intervened") entry.terminal = receipt;
    const result = await receipt;
    if (kind === "artifact" && payload.kind === "image" && result.artifact?.artifact_id) {
      this.screenshots.delete(entry.id);
      this.screenshots.set(entry.id, {
        session_id: entry.owner.session_id, run_id: entry.owner.run_id,
        execution_id: entry.id, artifact_id: result.artifact.artifact_id,
      });
      if (this.screenshots.size > 16) this.screenshots.delete(this.screenshots.keys().next().value!);
      this.notify();
    }
    return result;
  }

  private update(entry: Execution, name: string, value: unknown) {
    if (entry.retired) return;
    if (!entry.dispatched) throw new Error("The original browser execution has not started.");
    if (name === "page-closed") {
      entry.io.closePageAccess();
      entry.page = undefined;
      if (this.selected?.execution === entry) this.selected = undefined;
      if (this.shown === entry) {
        this.shown = undefined;
        this.returnFocus((value as { focused?: boolean })?.focused);
      }
    } else if (name === "state") {
      const pages = (value as Pick<BrowserState, "executions">).executions;
      const page = pages[0];
      if (pages.length > 1 || (page && (page.id !== entry.id || page.session_id !== entry.owner.session_id ||
          page.run_id !== entry.owner.run_id || page.generation !== entry.owner.generation))) {
        throw new Error("Browser worker reported a page outside its original execution.");
      }
      // The service's private capability probe has no workspace tab or user inspection authority.
      entry.page = entry.owner.session_id ? page : undefined;
    } else throw new Error("Unsupported isolated browser event.");
    this.notify();
  }

  private retire(entry: Execution) {
    entry.retired = true;
    entry.io.closePageAccess();
    entry.worker?.stop();
    if (this.selected?.execution === entry) this.selected = undefined;
    if (this.shown === entry) this.shown = undefined;
    if (entry.page) {
      entry.page = undefined;
      this.notify();
    }
  }

  cancel(id: string) {
    const entry = this.executions.get(id);
    if (entry) this.retire(entry);
  }

  display(sessionId: string, id: string | null, rectangle?: BrowserRectangle, offset = { x: 0, y: 0 }) {
    const entry = id ? this.executions.get(id) : undefined;
    if (id && !rectangle && !entry) return;
    if (id && entry?.owner.session_id !== sessionId) throw new Error("Browser preview owner mismatch.");
    if (!id || !rectangle) {
      const selected = this.selected?.execution;
      if (!selected || selected.owner.session_id !== sessionId || (id && selected !== entry)) return;
      return this.select(undefined);
    }
    if (!entry?.page) return;
    if (!placeBrowserSurface(this.window, rectangle)) {
      if (this.selected?.execution === entry) void this.select(undefined).catch(() => {});
      throw new Error("Browser preview exceeds its owning window.");
    }
    return this.select({ execution: entry, rectangle, offset });
  }

  private select(selection: Selection | undefined) {
    this.selected = selection;
    const result = this.presentation.then(async () => {
      if (this.selected !== selection) return;
      const previous = this.shown;
      if (previous && previous !== selection?.execution) {
        this.shown = undefined;
        try {
          this.returnFocus((await this.place(previous, {}))?.focused);
        } catch {
          this.retire(previous);
          await previous.worker?.closed;
        }
      }
      if (!selection || this.selected !== selection || !selection.execution.page || !this.window.isVisible()) return;
      const placement = placeBrowserSurface(this.window, selection.rectangle);
      if (!placement) return this.place(selection.execution, {}).then(() => {});
      const origin = this.window.getContentBounds();
      this.shown = selection.execution;
      await this.place(selection.execution, {
        bounds: { ...placement.bounds, x: origin.x + placement.bounds.x, y: origin.y + placement.bounds.y },
        offset: {
          x: Math.round(selection.offset.x * placement.zoom), y: Math.round(selection.offset.y * placement.zoom),
        },
      });
    });
    this.presentation = result.catch(() => {});
    return result;
  }

  private returnFocus(focused?: boolean) {
    if (this.window.isDestroyed() || this.window.studioContents.isDestroyed()) return;
    if (!this.window.isFocused()) returnBrowserFocus(this.window);
    else if (focused) this.window.studioContents.focus();
  }

  private async place(entry: Execution, value: WorkerPlacement) {
    const worker = entry.worker;
    if (!worker) return;
    // A wedged native window must lose its own job before another source covers the Studio panel.
    const deadline = setTimeout(() => worker.stop(), 1000);
    try {
      return await (await worker.ready).call<{ focused: boolean }>("display", value);
    } finally {
      clearTimeout(deadline);
    }
  }

  control(sessionId: string, id: string, finish: boolean) {
    const entry = this.executions.get(id);
    if (!entry?.page || entry.owner.session_id !== sessionId) throw new Error("Browser inspection owner mismatch.");
    if (!finish && this.selected?.execution !== entry)
      throw new Error("Show the preview before requesting inspection.");
    return this.presentation.then(async () => {
      if (!finish && this.shown !== entry) throw new Error("Show the preview before requesting inspection.");
      return (await entry.worker!.ready).call<void>("control", finish);
    });
  }

  reset() {
    this.selected = this.shown = undefined;
    this.screenshots.clear();
  }
}
