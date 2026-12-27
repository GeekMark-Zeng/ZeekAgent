import {
  dialog,
  ipcMain,
  shell,
  type IpcMainInvokeEvent,
  type IpcMainEvent,
} from "electron";
import type { StudioWindow } from "../main/window";
import { BrowserHost } from "../browser/host";
import { installedBrowserWorker } from "../browser/worker-process";
import { BrowserTabs } from "../browser/tabs";
import { validateBrowserTabRequest } from "../../../contracts/ipc/tab-contract";
import {
  validateBrowserDisplay,
  validateBrowserControl,
} from "../../../contracts/ipc/browser";
import { join, basename, dirname } from "node:path";
import { randomUUID } from "node:crypto";
import { CoreClient } from "../transport/http";
import { requestLane } from "../transport/capacity";
import { errorDetail, failure } from "../transport/errors";
import type { RuntimeRequest, Subscription } from "../../../contracts/ipc/bridge";
import type { StreamPacket } from "../../../contracts/ipc/stream-packet";
import {
  createDirectTransport,
  type ServiceTransport,
  type TransportFactory,
} from "../transport/service";
import { validateIdentity } from "../transport/contract";
import { ActivityRegistry } from "./activity";
import { diagnosticOperation, externalUrl, trustedAppUrl, validateCall } from "./validation";
import { writeVerificationMarkdown } from "./verification-markdown";
import {
  desktopProtocolVersion,
  type IpcCall,
  type IpcResult,
} from "../../../contracts/ipc/bridge";
import { ServiceManager } from "../service/manager";
import {
  providerRuntime,
  validateRuntimeRequest,
} from "../service/provider-runtime";
import type { DiagnosticLog } from "../main/diagnostics";
import type {
  BridgeEvent,
  ConnectionMode,
  ServiceRequest,
} from "../../../packages/client-sdk/protocol";
import { readTransferredState } from "../main/state-transfer";
import { AcknowledgedDelivery } from "./delivery";
import { MenuWindows } from "../main/menus";
import { validateMenuRequest } from "./menu-validation";

export class DesktopHost {
  readonly menus: MenuWindows;
  readonly browser: BrowserHost;
  readonly browsing: BrowserTabs;
  readonly activity = new ActivityRegistry();
  private client?: CoreClient;
  private transport?: ServiceTransport;
  private connecting?: Promise<BridgeEvent>;
  private connectionSerial = Promise.resolve();
  private acks = new Map<string, (sequence: number, epoch: string) => void>();
  private documentEpoch = randomUUID();
  private closing = false;
  constructor(
    private window: StudioWindow,
    private manager: ServiceManager,
    private log: DiagnosticLog,
    private development: boolean,
    private statePath: string,
    private transportFactory: TransportFactory = createDirectTransport,
  ) {
    this.menus = new MenuWindows(window, development);
    this.browsing = new BrowserTabs(window);
    this.browser = new BrowserHost(
      window,
      join(manager.paths.runtime, "browser_sdk"),
      join(dirname(manager.paths.userData), "tmp", "browser-previews", basename(manager.paths.userData)),
      this.log,
      installedBrowserWorker(manager.paths.runtime),
    );
  }
  private authorize(event: IpcMainEvent | IpcMainInvokeEvent) {
    if (
      this.closing ||
      this.window.isDestroyed() ||
      event.sender !== this.window.studioContents ||
      event.senderFrame !== this.window.studioContents.mainFrame ||
      !trustedAppUrl(event.senderFrame.url, this.development)
    )
      throw failure(
        "ipc_forbidden",
        "This frame is not authorized to use desktop capabilities.",
      );
  }
  private requireOpen() {
    if (this.closing || this.window.isDestroyed())
      throw failure("studio_exiting", "Studio is shutting down.");
  }
  install(reviewReset?: (language: "en" | "zh-CN") => Promise<void>) {
    this.menus.install();
    if (reviewReset) ipcMain.handle("studio:review-factory-reset", async (event, language, ...extra) => {
      this.authorize(event);
      if ((language !== "en" && language !== "zh-CN") || extra.length || this.connecting)
        throw failure("invalid_request", "Invalid maintenance request.");
      this.manager.runtimePaths(this.getClient().endpoint.href);
      await reviewReset(language);
    });
    ipcMain.handle("studio:call", async (event, value): Promise<IpcResult> => {
      let call: IpcCall | undefined;
      try {
        this.authorize(event);
        call = validateCall(value);
        return { ok: true, value: await this.call(call) };
      } catch (error) {
        this.log.record("desktop_request_failed", {
          operation: diagnosticOperation(call),
          code: errorDetail(error).code,
        });
        return { ok: false, error: errorDetail(error) };
      }
    });
    ipcMain.handle("studio:cancel", (event, id) => {
      this.authorize(event);
      this.activity.cancel(id);
    });
    ipcMain.handle(
      "studio:subscribe",
      async (event, value): Promise<IpcResult> => {
        try {
          this.authorize(event);
          this.startSubscription(value);
          return { ok: true, value: null };
        } catch (error) {
          return { ok: false, error: errorDetail(error) };
        }
      },
    );
    ipcMain.on("studio:ack", (event, value) => {
      try {
        this.authorize(event);
        if (
          !value ||
          typeof value.id !== "string" ||
          !Number.isSafeInteger(value.sequence) ||
          typeof value.epoch !== "string"
        )
          return;
        this.acks.get(value.id)?.(value.sequence, value.epoch);
      } catch {
        /* Untrusted or stale acknowledgements cannot advance a stream. */
      }
    });
    this.window.studioContents.on(
      "did-start-navigation",
      (_event, _url, sameDocument, mainFrame) => {
        if (mainFrame && !sameDocument) {
          this.documentEpoch = randomUUID();
          this.activity.reset();
        }
      },
    );
    this.window.on("resize", () => {
      if (!this.window.isDestroyed())
        this.window.studioContents.send("studio:resized");
    });
    this.window.studioContents.on("destroyed", () => this.activity.reset());
  }
  private getClient() {
    if (!this.transport)
      throw failure(
        "service_not_ready",
        "Connect to the background service before sending requests.",
      );
    return this.transport;
  }
  private async call(input: IpcCall): Promise<unknown> {
    const { method, id, args } = input;
    if (method === "browsing")
      return this.browsing.request(validateBrowserTabRequest(args.request));
    if (method === "browser") {
      if (args.action === "state") return this.browser.state();
      if (args.action === "inspect" || args.action === "finish") {
        const request = validateBrowserControl(args.request);
        await this.browser.control(
          request.sessionId,
          request.executionId,
          args.action === "finish",
        );
        return null;
      }
      const request = validateBrowserDisplay(args.request);
      await this.browser.display(
        request.sessionId,
        request.executionId,
        request.rectangle,
        request.offset,
      );
      return null;
    }
    if (method === "menu") {
      const request = validateMenuRequest(args.request);
      if (request.action === "configure") return this.menus.configure(request);
      if (request.action === "show") this.menus.show(request.popupId);
      else this.menus.close(request.popupId);
      return null;
    }
    if (method === "handshake")
      return {
        version: desktopProtocolVersion,
        capabilities: ["browser-preview-v1", "browser-tabs-v1"],
        state: await readTransferredState(this.statePath),
      };
    if (method === "diagnostic") {
      this.log.record(
        args.category === "HeapUsage" ? "frontend_memory" : "frontend_error",
        {
          source: args.source,
          category: String(args.category).replace(/[^a-z0-9]/gi, ""),
          stack: args.stack,
        },
      );
      return null;
    }
    if (method === "window") {
      if (args.action === "isMaximized") return this.window.isMaximized();
      if (args.action === "minimize") this.window.minimize();
      if (args.action === "toggleMaximize")
        this.window.isMaximized()
          ? this.window.unmaximize()
          : this.window.maximize();
      if (args.action === "close") this.window.close();
      return null;
    }
    if (method === "connection") {
      if (!this.connecting || args.mode != null || args.endpoint != null) {
        const promise = this.connectionSerial
          .catch(() => {})
          .then(async () => {
            this.requireOpen();
            this.activity.reset();
            const previous = this.client;
            const previousTransport = this.transport;
            this.client = undefined;
            this.transport = undefined;
            try {
              await this.browser.shutdown();
            } finally {
              await previousTransport?.close();
              previous?.close();
            }
            this.requireOpen();
            const info = await this.manager.connect(
              args.endpoint as string | null,
              args.mode as ConnectionMode | null,
            );
            this.requireOpen();
            this.client = new CoreClient(info.endpoint);
            this.transport = this.transportFactory(this.client);
            this.browsing.protectService(info.endpoint);
            const key = this.manager.browserPairingKey(info.endpoint);
            // Only the active, owned directory may retire pre-migration leases.
            // A paired service owns a different directory from the frozen source.
            const legacy = key && info.mode === "managed" && info.data_dir === this.manager.paths.dataDir
              ? join(this.manager.paths.dataDir, "browser-previews")
              : undefined;
            await this.browser
              .attach(this.client, key, legacy)
              .catch(async (error) => {
                this.requireOpen();
                await this.browser.unavailable(error);
                this.log.record("browser_host_unavailable", {
                  category: "BrowserHostInitialization",
                });
              });
            this.requireOpen();
            return { type: "connection" as const, request_id: id, ...info };
          });
        this.connectionSerial = promise.then(
          () => {},
          () => {},
        );
        this.connecting = promise;
        void promise
          .finally(() => {
            if (this.connecting === promise) this.connecting = undefined;
          })
          .catch(() => {});
      }
      const connected = await this.connecting;
      this.requireOpen();
      return { ...connected, request_id: id };
    }
    let acknowledgement:
      ((sequence: number, identity: string) => void) | undefined;
    return this.activity
      .run(
        id,
        async (signal, epoch) => {
          const assertCurrent = () => {
            if (signal.aborted || epoch !== this.activity.epoch)
              throw failure(
                "client_cancelled",
                "Client request cancelled. Service execution is unchanged.",
              );
          };
          const delivery = new AcknowledgedDelivery(
            (value) =>
              this.window.studioContents.send("studio:progress", value),
            () => {},
          );
          acknowledgement = (sequence, identity) =>
            delivery.acknowledge(sequence, identity);
          this.acks.set(id, acknowledgement);
          const progress = async (event: BridgeEvent) => {
            if (
              signal.aborted ||
              epoch !== this.activity.epoch ||
              this.window.isDestroyed()
            )
              return false;
            return await delivery.send(event, signal);
          };
          if (method === "directory") {
            const selected = await dialog.showOpenDialog(this.window, {
              properties: ["openDirectory"],
            });
            assertCurrent();
            return {
              type: "selection",
              request_id: id,
              path: selected.canceled ? null : (selected.filePaths[0] ?? null),
            };
          }
          if (method === "external") {
            await shell.openExternal(externalUrl(String(args.url)));
            assertCurrent();
            return {
              type: "response",
              request_id: id,
              response: { status: 204, headers: {}, data: null },
            };
          }
          const client = this.getClient();
          if (method === "service")
            return {
              type: "response",
              request_id: id,
              response: await client.request(
                args.request as ServiceRequest,
                signal,
              ),
            };
          if (method === "sdk") {
            const request = args.request as RuntimeRequest;
            validateRuntimeRequest(request);
            const paths = this.manager.runtimePaths(client.endpoint.href);
            const data = await providerRuntime(paths, request, signal);
            assertCurrent();
            return {
              type: "response",
              request_id: id,
              response: { status: 200, headers: {}, data },
            };
          }
          if (method === "upload") {
            if (
              !["message", "import", "evidence"].includes(String(args.purpose))
            )
              throw failure("invalid_purpose", "Invalid artifact purpose.");
            const selected = await dialog.showOpenDialog(this.window, {
              properties: ["openFile"],
            });
            assertCurrent();
            if (selected.canceled || !selected.filePaths[0])
              throw failure(
                "client_cancelled",
                "Client request cancelled. Service execution is unchanged.",
              );
            return {
              type: "response",
              request_id: id,
              response: await client.upload(
                {
                  id,
                  path: selected.filePaths[0],
                  purpose: String(args.purpose),
                  sessionId: args.sessionId as string | null,
                },
                signal,
                progress,
              ),
            };
          }
          if (method === "verificationMarkdown") {
            const revision = Number(args.revision);
            const selected = await dialog.showSaveDialog(this.window, {
              defaultPath: revision ? `acceptance-report-v${revision}.md` : "acceptance-report.md",
              filters: [{ name: "Markdown", extensions: ["md"] }],
            });
            assertCurrent();
            if (selected.canceled || !selected.filePath)
              throw failure("client_cancelled", "Client request cancelled. Service execution is unchanged.");
            const bytes = await writeVerificationMarkdown(selected.filePath, String(args.markdown), signal);
            return { type: "file_saved", request_id: id, path: selected.filePath, bytes };
          }
          if (method === "download") {
            const selected = await dialog.showSaveDialog(this.window, {
              defaultPath: basename(String(args.filename)) || "artifact",
            });
            assertCurrent();
            if (selected.canceled || !selected.filePath)
              throw failure(
                "client_cancelled",
                "Client request cancelled. Service execution is unchanged.",
              );
            const bytes = await client.download(
              {
                id,
                artifactId: String(args.artifactId),
                destination: selected.filePath,
              },
              signal,
              progress,
            );
            return {
              type: "file_saved",
              request_id: id,
              path: selected.filePath,
              bytes,
            };
          }
          throw failure("invalid_ipc", "Unsupported desktop operation.");
        },
        method === "service"
          ? requestLane((args.request as ServiceRequest).operation)
          : ["upload", "download", "sdk", "verificationMarkdown"].includes(method)
            ? "transfer"
            : "normal",
      )
      .finally(() => {
        if (acknowledgement && this.acks.get(id) === acknowledgement)
          this.acks.delete(id);
      });
  }
  private startSubscription(value: unknown) {
    if (!value || typeof value !== "object" || Array.isArray(value))
      throw failure("invalid_ipc", "Invalid subscription.");
    const input = value as Subscription;
    validateIdentity(input.subscription_id);
    if (
      Object.keys(input).some(
        (key) =>
          ![
            "subscription_id",
            "session_id",
            "run_id",
            "workspace_id",
            "after",
            "exclude_deltas",
          ].includes(key),
      ) ||
      [input.session_id, input.run_id, input.workspace_id, input.after].some(
        (item) =>
          item != null &&
          (typeof item !== "string" ||
            item.length > 8192 ||
            /[\r\n\0]/.test(item)),
      ) ||
      (input.exclude_deltas != null &&
        typeof input.exclude_deltas !== "boolean") ||
      (input.workspace_id != null &&
        (!input.workspace_id ||
          input.session_id != null ||
          input.run_id != null ||
          input.after != null))
    )
      throw failure("invalid_ipc", "Invalid subscription scope.");
    const client = this.getClient();
    const registration = this.activity.begin(input.subscription_id, "stream");
    const epoch = this.documentEpoch;
    const signal = registration.controller.signal;
    const delivery = new AcknowledgedDelivery<StreamPacket>(
      (value) => this.window.studioContents.send("studio:stream", value),
      () => {
        if (!this.window.isDestroyed() && epoch === this.documentEpoch)
          this.window.studioContents.send("studio:stream", {
            epoch: delivery.epoch,
            sequence: -1,
            event: {
              type: "stream_state",
              subscription_id: input.subscription_id,
              state: "reset_required",
              error: {
                code: "stream_consumer_stalled",
                message:
                  "Live updates could not be consumed. Restore the saved snapshot to continue.",
                retryable: true,
              },
            },
          });
      },
    );
    this.acks.set(input.subscription_id, (ack, generation) =>
      delivery.acknowledge(ack, generation),
    );
    const send = async (event: StreamPacket) => {
      if (
        signal.aborted ||
        epoch !== this.documentEpoch ||
        this.window.isDestroyed()
      )
        return false;
      return await delivery.send(event, signal);
    };
    void client
      .subscribe(input, signal, send, events => send({
        type: "stream_batch", subscription_id: input.subscription_id, events,
      }))
      .catch((error) =>
        this.log.record("stream_failed", { code: errorDetail(error).code }),
      )
      .finally(() => {
        this.acks.delete(input.subscription_id);
        this.activity.finish(input.subscription_id, registration.controller);
      });
  }
  async shutdown() {
    this.closing = true;
    this.menus.closeAll();
    await this.log.measure("desktop_shutdown_browser_tabs", () =>
      this.browsing.shutdown(),
    );
    await this.log.measure("desktop_shutdown_browser_tasks", () =>
      this.browser.shutdown(),
    );
    this.activity.reset();
    await this.transport?.close();
    this.transport = undefined;
    this.client?.close();
    this.client = undefined;
    await this.log.measure("desktop_shutdown_service", () =>
      this.manager.shutdown(),
    );
    // Cancel pairing and owned startup before joining connections that
    // might be awaiting those very operations.
    await this.connectionSerial;
    await this.log.flush();
  }
}
