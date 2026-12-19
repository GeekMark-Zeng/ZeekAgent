import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import type { DesktopBridge } from "../../contracts/ipc/bridge";

const electron = vi.hoisted(() => ({
  invoke: vi.fn().mockResolvedValue({ ok: true }),
  send: vi.fn(),
  on: vi.fn(),
  expose: vi.fn(),
}));
vi.mock("electron", () => ({
  ipcRenderer: electron, contextBridge: { exposeInMainWorld: electron.expose }, webFrame: {},
}));

let bridge: DesktopBridge;
let receive: (event: unknown, envelope: unknown) => void;
beforeAll(async () => {
  await import("../../apps/desktop/preload/index");
  bridge = electron.expose.mock.calls.find(([name]) => name === "zeekDesktop")![1];
  receive = electron.on.mock.calls.find(([name]) => name === "studio:stream")![1];
});
beforeEach(() => {
  electron.send.mockClear();
  electron.invoke.mockClear();
});

function packet(id: string, other = id) {
  return {
    epoch: "document-8", sequence: 37,
    event: { type: "stream_batch", subscription_id: id,
      events: [id, other, id].map((subscription_id, index) => ({
        type: "stream_event", subscription_id, event: { type: "run.status" }, cursor: "cursor-" + index,
      })) },
  };
}

it("exposes only ordered individual events and acknowledges the batch after the last callback", () => {
  const calls: string[] = [];
  const stop = bridge.subscribe({ subscription_id: "active" }, event => {
    expect(electron.send).not.toHaveBeenCalled();
    if (event.type === "stream_event") calls.push(event.cursor);
  });
  receive({}, packet("active"));
  expect(calls).toEqual(["cursor-0", "cursor-1", "cursor-2"]);
  expect(electron.send).toHaveBeenCalledExactlyOnceWith("studio:ack",
    { id: "active", sequence: 37, epoch: "document-8" });
  stop();
});

it("does not expose even a prefix from a batch containing a foreign subscription", () => {
  const listener = vi.fn();
  bridge.subscribe({ subscription_id: "owner" }, listener);
  receive({}, packet("owner", "foreign"));
  expect(listener).not.toHaveBeenCalled();
  expect(electron.send).not.toHaveBeenCalled();
  expect(electron.invoke).toHaveBeenCalledWith("studio:cancel", "owner");
});

it("stops within the batch on cancellation without acknowledging unseen events", () => {
  const seen: string[] = [];
  const stop = bridge.subscribe({ subscription_id: "cancel" }, event => {
    if (event.type === "stream_event") seen.push(event.cursor);
    stop();
  });
  receive({}, packet("cancel"));
  expect(seen).toEqual(["cursor-0"]);
  expect(electron.send).not.toHaveBeenCalled();
  expect(electron.invoke).toHaveBeenCalledWith("studio:cancel", "cancel");
});
