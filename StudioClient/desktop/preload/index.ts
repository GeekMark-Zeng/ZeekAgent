import { contextBridge, ipcRenderer, webFrame } from "electron";
import {
  desktopProtocolVersion,
  type DesktopBridge,
  type Diagnostic,
  type IpcResult,
  type Progress,
  type TerminalEvent,
} from "../shared/bridge";
import type { BridgeEvent } from "../../src/bridge/protocol";
import type { Delivery } from "../ipc/delivery";
import { maxStreamBatch, type StreamPacket } from "../shared/stream-packet";
import type { BrowserState } from "../browser/contract";
import {
  isBrowserTabId,
  type BrowserTabId,
  type BrowserTabsState,
} from "../browser/tab-contract";
const browsingListeners = new Set<(state: BrowserTabsState) => void>();
const browsingOpened = new Set<(id: BrowserTabId) => void>();
ipcRenderer.on("studio:browsing-state", (_event, state: BrowserTabsState) => {
  for (const listener of browsingListeners) listener(state);
});
ipcRenderer.on("studio:browsing-opened", (_event, id: unknown) => {
  if (isBrowserTabId(id)) for (const listener of browsingOpened) listener(id);
});
const browserListeners = new Set<(state: BrowserState) => void>();
ipcRenderer.on("studio:browser-state", (_event, state: BrowserState) => {
  for (const listener of browserListeners) listener(state);
});

const streams = new Map<string, (event: BridgeEvent) => void>();
const progress = new Map<string, Progress>();
const resized = new Set<() => void>();
const menuClosed = new Set<(popupId: string) => void>();
ipcRenderer.on("studio:menu-closed", (_event, id: unknown) => {
  if (typeof id === "string") for (const callback of menuClosed) callback(id);
});
async function call<T>(
  method: string,
  id: string,
  args: Record<string, unknown>,
): Promise<T> {
  const result: IpcResult = await ipcRenderer.invoke("studio:call", {
    version: desktopProtocolVersion,
    method,
    id,
    args,
  });
  if (!result.ok) throw new Error(result.error.message);
  return result.value as T;
}
async function terminal(
  method: string,
  id: string,
  args: Record<string, unknown>,
  listener?: Progress,
): Promise<TerminalEvent> {
  progress.set(id, listener || (() => {}));
  try {
    const result: IpcResult = await ipcRenderer.invoke("studio:call", {
      version: desktopProtocolVersion,
      method,
      id,
      args,
    });
    return result.ok
      ? (result.value as TerminalEvent)
      : { type: "error", request_id: id, error: result.error };
  } finally {
    progress.delete(id);
  }
}
ipcRenderer.on("studio:progress", (_event, value: Delivery) => {
  const event = value.event;
  if (event.type !== "transfer_progress" || !progress.has(event.request_id))
    return;
  try {
    progress.get(event.request_id)?.(event);
    ipcRenderer.send("studio:ack", {
      id: event.request_id,
      sequence: value.sequence,
      epoch: value.epoch,
    });
  } catch {
    void ipcRenderer.invoke("studio:cancel", event.request_id);
  }
});
ipcRenderer.on(
  "studio:stream",
  (_event, value: Delivery<StreamPacket>) => {
    const event = value.event;
    if (!("subscription_id" in event)) return;
    const listener = streams.get(event.subscription_id);
    if (!listener) return;
    try {
      if (event.type === "stream_batch") {
        if (!Array.isArray(event.events) || !event.events.length || event.events.length > maxStreamBatch ||
          event.events.some(item => item.type !== "stream_event" || item.subscription_id !== event.subscription_id)) {
          throw new Error("Invalid stream batch.");
        }
        for (const item of event.events) {
          listener(item);
          if (streams.get(event.subscription_id) !== listener) return;
        }
      } else {
        listener(event);
      }
      ipcRenderer.send("studio:ack", {
        id: event.subscription_id,
        sequence: value.sequence,
        epoch: value.epoch,
      });
    } catch {
      if (streams.get(event.subscription_id) === listener) {
        streams.delete(event.subscription_id);
        void ipcRenderer.invoke("studio:cancel", event.subscription_id);
      }
    }
  },
);
ipcRenderer.on("studio:resized", () => {
  for (const callback of resized) callback();
});
const bridge: DesktopBridge = {
  browsing: {
    request: (request) => call("browsing", crypto.randomUUID(), { request }),
    onChanged: (callback) => {
      browsingListeners.add(callback);
      return () => {
        browsingListeners.delete(callback);
      };
    },
    onOpened: (callback) => {
      browsingOpened.add(callback);
      return () => {
        browsingOpened.delete(callback);
      };
    },
  },
  browser: {
    zoomFactor: () => webFrame.getZoomFactor(),
    state: () => call("browser", crypto.randomUUID(), { action: "state" }),
    display: (request) =>
      call("browser", crypto.randomUUID(), { action: "display", request }),
    inspect: (request, finish = false) =>
      call("browser", crypto.randomUUID(), {
        action: finish ? "finish" : "inspect",
        request,
      }),
    onChanged: (callback) => {
      browserListeners.add(callback);
      return () => {
        browserListeners.delete(callback);
      };
    },
  },
  menus: {
    configure: (request) => call("menu", crypto.randomUUID(), { request }),
    show: (popupId) =>
      call("menu", crypto.randomUUID(), {
        request: { action: "show", popupId },
      }),
    close: (popupId) =>
      call("menu", crypto.randomUUID(), {
        request: { action: "close", popupId },
      }),
    onClosed: (callback) => {
      menuClosed.add(callback);
      return () => {
        menuClosed.delete(callback);
      };
    },
  },
  version: desktopProtocolVersion,
  handshake: () => call("handshake", crypto.randomUUID(), {}),
  serviceRequest: (request) =>
    terminal("service", request.request_id, { request }),
  configure: async (id, endpoint, mode, onUpgrade) => {
    const progress = (_event: unknown, active: unknown) => {
      if (typeof active === "boolean") onUpgrade?.(active);
    };
    ipcRenderer.on("studio:database-upgrade", progress);
    try {
      return await terminal("connection", id, {
        endpoint: endpoint ?? null,
        mode: mode ?? null,
      });
    } finally {
      ipcRenderer.off("studio:database-upgrade", progress);
    }
  },
  providerRuntime: (id, request) => terminal("sdk", id, { request }),
  chooseDirectory: (id) => terminal("directory", id, {}),
  uploadFile: (id, purpose, sessionId, callback) =>
    terminal("upload", id, { purpose, sessionId }, callback),
  downloadFile: (id, artifactId, filename, callback) =>
    terminal("download", id, { artifactId, filename }, callback),
  saveVerificationMarkdown: (id, markdown, revision) => terminal("verificationMarkdown", id, { markdown, revision }),
  openExternal: (id, url) => terminal("external", id, { url }),
  listSystemFonts: async (id) => {
    try {
      const query = (
        globalThis as unknown as {
          queryLocalFonts(): Promise<{ family: string }[]>;
        }
      ).queryLocalFonts;
      if (!query) throw new Error("Local font access is unavailable.");
      const families = [
        ...new Map(
          (await query())
            .filter((font) => font.family.trim())
            .map((font) => [font.family.toLowerCase(), font.family]),
        ).values(),
      ].sort((a, b) =>
        a.toLowerCase() < b.toLowerCase()
          ? -1
          : a.toLowerCase() > b.toLowerCase()
            ? 1
            : a < b
              ? -1
              : a > b
                ? 1
                : 0,
      );
      if (!families.length)
        throw new Error(
          "The system font collection did not return any installed fonts.",
        );
      return {
        type: "response",
        request_id: id,
        response: { status: 200, headers: {}, data: { families } },
      };
    } catch {
      return {
        type: "error",
        request_id: id,
        error: {
          code: "system_fonts_unavailable",
          message: "Unable to read installed fonts.",
          retryable: false,
        },
      };
    }
  },
  cancel: (id) => ipcRenderer.invoke("studio:cancel", id),
  subscribe: (input, listener) => {
    const id = input.subscription_id;
    streams.set(id, listener);
    void ipcRenderer
      .invoke("studio:subscribe", input)
      .then((result: IpcResult) => {
        if (!result.ok)
          streams.get(id)?.({
            type: "stream_state",
            subscription_id: id,
            state: "failed",
            error: result.error,
          });
      })
      .catch(() =>
        streams.get(id)?.({
          type: "stream_state",
          subscription_id: id,
          state: "failed",
          error: {
            code: "ipc_error",
            message:
              "Live updates disconnected. Reconnect to restore the session.",
            retryable: true,
          },
        }),
      );
    return () => {
      streams.delete(id);
      void ipcRenderer.invoke("studio:cancel", id);
    };
  },
  diagnostic: (report: Diagnostic) =>
    call("diagnostic", crypto.randomUUID(), { ...report }),
  window: {
    minimize: () => call("window", crypto.randomUUID(), { action: "minimize" }),
    toggleMaximize: () =>
      call("window", crypto.randomUUID(), { action: "toggleMaximize" }),
    close: () => call("window", crypto.randomUUID(), { action: "close" }),
    isMaximized: () =>
      call("window", crypto.randomUUID(), { action: "isMaximized" }),
    onResized: async (callback) => {
      resized.add(callback);
      return () => {
        resized.delete(callback);
      };
    },
  },
};
contextBridge.exposeInMainWorld("zeekDesktop", Object.freeze(bridge));
