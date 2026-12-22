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
  },
}));
vi.mock("../../apps/desktop/browser/tabs", () => ({
  BrowserTabs: class {
    protectService() {}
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
      probe.attached(key, legacy);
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
  probe.attached.mockClear();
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
  };
  const host = new DesktopHost(
    window as unknown as StudioWindow,
    manager as unknown as ServiceManager,
    { record: vi.fn() } as unknown as DiagnosticLog,
    false,
    "",
  );
  host.install();
  const invoke = (method: string, args: object, id = randomUUID()) =>
    probe.handlers.get("studio:call")!(
      { sender: contents, senderFrame: frame },
      { version: 1, id, method, args },
    );
  return { invoke, key, local, dataDir };
}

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
