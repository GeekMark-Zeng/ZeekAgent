import { randomUUID } from "node:crypto";
import { join, resolve } from "node:path";
import { expect, it, vi } from "vitest";
import { DesktopHost } from "../../apps/desktop/ipc/host";
import type { StudioWindow } from "../../apps/desktop/main/window";
import type { ServiceManager } from "../../apps/desktop/service/manager";
import type { DiagnosticLog } from "../../apps/desktop/main/diagnostics";

const probe = vi.hoisted(() => ({
  handlers: new Map<string, (...args: any[]) => any>(),
  shutdown: vi.fn(async () => {}),
  root: vi.fn(),
  attached: vi.fn(),
  requests: vi.fn(async () => ({ status: 200, headers: {}, data: {} })),
}));
vi.mock("electron", () => ({
  dialog: {},
  shell: {},
  ipcMain: {
    handle: (name: string, handler: (...args: any[]) => any) =>
      probe.handlers.set(name, handler),
    on: vi.fn(),
  },
}));
vi.mock("../../apps/desktop/main/menus", () => ({
  MenuWindows: class {
    install() {}
    closeAll() {}
  },
}));
vi.mock("../../apps/desktop/browser/tabs", () => ({
  BrowserTabs: class {
    protectService() {}
    async shutdown() {}
  },
}));
vi.mock("../../apps/desktop/browser/host", () => ({
  BrowserHost: class {
    constructor(_window: unknown, _sdk: string, scratch: string) {
      probe.root(scratch);
    }
    shutdown() {
      return probe.shutdown();
    }
    async attach(_client: unknown, key: string | null, legacy?: string) {
      await probe.attached(key, legacy);
    }
  },
}));
vi.mock("../../apps/desktop/transport/http", () => ({
  CoreClient: class {
    endpoint: URL;
    constructor(endpoint: string) {
      this.endpoint = new URL(endpoint);
    }
    close() {}
    request() {
      return probe.requests();
    }
  },
}));

function fixture(
  service: "external" | "paired" | "direct" = "external",
  packaged = false,
) {
  probe.handlers.clear();
  probe.root.mockClear();
  probe.attached.mockReset();
  probe.requests.mockClear();
  probe.shutdown.mockResolvedValue(undefined);
  const frame = { url: "studio://app/" };
  const contents = { mainFrame: frame, on: vi.fn() };
  const window = {
    studioContents: contents,
    isDestroyed: () => false,
    on: vi.fn(),
  };
  const local = resolve(".dev/studio-client/tmp/connection", randomUUID());
  const dataDir = join(local, packaged ? "core" : "core-dev");
  const userData = join(local, packaged ? "electron" : "electron-dev");
  const key = service === "external" ? null : randomUUID();
  const manager = {
    paths: {
      runtime: resolve("desktop-resources/core-runtime"),
      dataDir,
      userData,
    },
    connect: async (endpoint: string) => ({
      endpoint,
      mode: service === "external" ? "external" : "managed",
      data_dir:
        service === "external"
          ? null
          : service === "paired"
            ? dataDir + ".native"
            : dataDir,
    }),
    browserPairingKey: () => key,
    shutdown: vi.fn(async () => {}),
  };
  const host = new DesktopHost(
    window as unknown as StudioWindow,
    manager as unknown as ServiceManager,
    {
      record: vi.fn(),
      measure: (_event: string, run: () => unknown) => run(),
      flush: vi.fn(),
    } as unknown as DiagnosticLog,
    false,
    "",
  );
  const review = vi.fn();
  host.install(review);
  const invoke = (method: string, args: object, id = randomUUID()) =>
    probe.handlers.get("studio:call")!(
      { sender: contents, senderFrame: frame },
      { version: 1, id, method, args },
    );
  return { invoke, key, local, dataDir, host, manager, review, contents, frame };
}

it("rejects maintenance IPC from a different frame", async () => {
  const { contents, frame, review } = fixture();
  const open = probe.handlers.get("studio:review-factory-reset")!;
  await expect(open({ sender: contents, senderFrame: { ...frame } }, "en")).rejects.toThrow();
  expect(review).not.toHaveBeenCalled();
});

it("does not accept renderer-selected reset paths", async () => {
  const { contents, frame, review } = fixture();
  const open = probe.handlers.get("studio:review-factory-reset")!;
  await expect(open({ sender: contents, senderFrame: frame }, "en", "custom")).rejects.toThrow();
  expect(review).not.toHaveBeenCalled();
});

it.each(["drain", "connect", "attach"] as const)(
  "settles a closing desktop without publishing a connection interrupted during %s",
  async (stage) => {
    const { host, manager, invoke } = fixture("direct");
    const original = manager.connect;
    const connect = vi.spyOn(manager, "connect");
    let enter!: () => void;
    const entered = new Promise<void>((ready) => { enter = ready; });
    let resume!: () => void;
    const blocked = new Promise<void>((ready) => { resume = ready; });
    const hold = async () => {
      enter();
      await blocked;
    };
    if (stage === "drain") probe.shutdown.mockImplementationOnce(hold);
    if (stage === "connect")
      connect.mockImplementationOnce(async (url) => { await hold(); return original(url); });
    if (stage === "attach") probe.attached.mockImplementationOnce(hold);
    const request = () => invoke("connection", { endpoint: "http://127.0.0.1:1111", mode: "managed" });
    const pending = request();
    await entered;
    const queued = request();
    const closing = host.shutdown();
    try {
      await vi.waitFor(() => expect(manager.shutdown).toHaveBeenCalledOnce());
    } finally {
      resume();
    }
    const stale = { ok: false, error: { code: "studio_exiting" } };
    expect(await pending).toMatchObject(stale);
    expect(await queued).toMatchObject(stale);
    await closing;
    expect(connect).toHaveBeenCalledTimes(stage === "drain" ? 0 : 1);
    expect(probe.attached).toHaveBeenCalledTimes(stage === "attach" ? 1 : 0);
  },
);

it.each(["external", "paired", "direct"] as const)(
  "keeps %s preview profiles out of all service data roots",
  async (service) => {
    const { invoke, key, local, dataDir } = fixture(service);
    expect(probe.root).toHaveBeenCalledWith(
      join(local, "tmp", "browser-previews", "electron-dev"),
    );
    expect(
      (
        await invoke("connection", {
          endpoint: "http://127.0.0.1:1111",
          mode: key ? "managed" : "external",
        })
      ).ok,
    ).toBe(true);
    expect(probe.attached).toHaveBeenCalledWith(
      key,
      service === "direct" ? join(dataDir, "browser-previews") : undefined,
    );
  },
);

it("separates packaged browser leases from development leases", () => {
  const { local } = fixture("direct", true);
  expect(probe.root).toHaveBeenCalledWith(
    join(local, "tmp", "browser-previews", "electron"),
  );
});

it("stops admitting service calls to the old endpoint before browser cleanup awaits", async () => {
  const { invoke } = fixture();
  expect(
    (
      await invoke("connection", {
        endpoint: "http://127.0.0.1:1111",
        mode: "external",
      })
    ).ok,
  ).toBe(true);
  let entered!: () => void;
  const stopping = new Promise<void>((resolve) => {
    entered = resolve;
  });
  let release!: () => void;
  const blocked = new Promise<void>((resolve) => {
    release = resolve;
  });
  probe.shutdown.mockImplementationOnce(async () => {
    entered();
    await blocked;
  });
  const switching = invoke("connection", {
    endpoint: "http://127.0.0.1:2222",
    mode: "external",
  });
  try {
    await stopping;
    const id = randomUUID();
    const response = await invoke(
      "service",
      {
        request: {
          request_id: id,
          operation: "getHealth",
          path: {},
          query: {},
          headers: {},
        },
      },
      id,
    );
    expect(response).toMatchObject({
      ok: false,
      error: { code: "service_not_ready" },
    });
    expect(probe.requests).not.toHaveBeenCalled();
  } finally {
    release();
    expect((await switching).ok).toBe(true);
  }
});
