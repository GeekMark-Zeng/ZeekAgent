// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { BridgeEvent, ServiceRequest } from "../src/bridge/protocol";
import type {
  DesktopBridge,
  Progress,
  TerminalEvent,
} from "../desktop/shared/bridge";
import {
  request,
  subscribe,
  nativeRequest,
  configureConnection,
} from "../src/bridge/channel-client";
const bridge = {
  serviceRequest: vi.fn(),
  configure: vi.fn(),
  cancel: vi.fn(async () => {}),
  subscribe: vi.fn(),
  downloadFile: vi.fn(),
};
beforeEach(() => {
  window.zeekDesktop = bridge as unknown as DesktopBridge;
});
afterEach(() => {
  delete window.zeekDesktop;
  vi.resetAllMocks();
});
it("waits for the managed connection result and preserves its identity", async () => {
  bridge.configure.mockImplementation(async (id, _endpoint, _mode) => ({
    type: "connection",
    request_id: id,
    endpoint: "http://127.0.0.1:43210/",
    mode: "managed",
    data_dir: "C:/studio/core",
    log_path: "C:/studio/core.log",
  }));
  const onUpgrade = vi.fn();
  expect(await configureConnection(undefined, "managed", onUpgrade)).toMatchObject({
    endpoint: "http://127.0.0.1:43210/",
    mode: "managed",
    data_dir: "C:/studio/core",
  });
  expect(bridge.configure).toHaveBeenCalledWith(
    expect.any(String),
    null,
    "managed",
    onUpgrade,
  );
});
it("waits for the business response and keeps response metadata", async () => {
  let complete!: (event: TerminalEvent) => void;
  bridge.serviceRequest.mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  let settled = false;
  const pending = request("getHealth").then((value) => {
    settled = true;
    return value;
  });
  await Promise.resolve();
  expect(settled).toBe(false);
  const input = bridge.serviceRequest.mock.calls[0][0] as ServiceRequest;
  complete({
    type: "response",
    request_id: input.request_id,
    response: {
      status: 200,
      headers: { etag: '"4"' },
      data: { status: "ready" },
    },
  });
  expect(await pending).toMatchObject({
    data: { status: "ready" },
    headers: { etag: '"4"' },
  });
});
it("propagates conflict identity without retrying", async () => {
  bridge.serviceRequest.mockImplementation(async (input) => ({
    type: "error",
    request_id: input.request_id,
    error: {
      code: "version_conflict",
      message: "Changed",
      retryable: false,
      status: 412,
      request_id: "server-1",
    },
  }));
  await expect(
    request("patchSession", {
      path: { session_id: "s1" },
      headers: { "If-Match": '"1"' },
      body: { title: "New" },
    }),
  ).rejects.toMatchObject({
    detail: { code: "version_conflict", request_id: "server-1", status: 412 },
  });
  expect(bridge.serviceRequest).toHaveBeenCalledOnce();
});
it("rejects a response for a different request", async () => {
  bridge.serviceRequest.mockResolvedValue({
    type: "response",
    request_id: crypto.randomUUID(),
    response: { status: 200, headers: {}, data: null },
  });
  await expect(request("getHealth")).rejects.toMatchObject({
    detail: { code: "ipc_identity" },
  });
});
it("refuses ordinary browser direct networking", async () => {
  delete window.zeekDesktop;
  await expect(request("getHealth")).rejects.toMatchObject({
    detail: { code: "desktop_required" },
  });
  expect(bridge.serviceRequest).not.toHaveBeenCalled();
});
it("closing a subscription prevents delivery of late stream messages", () => {
  let observe!: (event: BridgeEvent) => void;
  const cancel = vi.fn();
  bridge.subscribe.mockImplementation((_scope, callback) => {
    observe = callback;
    return cancel;
  });
  const callback = vi.fn();
  const stop = subscribe({ run_id: "r1", after: "signed-cursor" }, callback);
  stop();
  observe({ type: "stream_state", subscription_id: "id", state: "failed" });
  expect(callback).not.toHaveBeenCalled();
  expect(cancel).toHaveBeenCalledOnce();
});
it("retains explicit request identity and reports transfer progress", async () => {
  const id = crypto.randomUUID();
  const progress = vi.fn();
  bridge.downloadFile.mockImplementation(
    async (requestId, _artifact, _filename, callback: Progress) => {
      callback({
        type: "transfer_progress",
        request_id: requestId,
        bytes: 3,
        total: 9,
      });
      return {
        type: "file_saved",
        request_id: requestId,
        path: "selected.txt",
        bytes: 9,
      };
    },
  );
  expect(
    await nativeRequest(
      "download_file",
      { artifactId: "a1", filename: "test.txt" },
      { requestId: id, onProgress: progress },
    ),
  ).toMatchObject({ type: "file_saved", request_id: id, bytes: 9 });
  expect(progress).toHaveBeenCalledWith(3, 9);
});
it("does not start a request that was cancelled before dispatch", async () => {
  const abort = new AbortController();
  abort.abort();
  await expect(
    request("getHealth", { signal: abort.signal }),
  ).rejects.toMatchObject({ detail: { code: "client_cancelled" } });
  expect(bridge.serviceRequest).not.toHaveBeenCalled();
  expect(bridge.cancel).not.toHaveBeenCalled();
});
it("cancels once and ignores late successful results without replaying", async () => {
  let complete!: (value: TerminalEvent) => void;
  bridge.serviceRequest.mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  const abort = new AbortController();
  const id = crypto.randomUUID();
  const pending = request("getHealth", { requestId: id, signal: abort.signal });
  abort.abort();
  await expect(pending).rejects.toMatchObject({
    detail: { code: "client_cancelled" },
  });
  complete({
    type: "response",
    request_id: id,
    response: { status: 200, headers: {}, data: "late" },
  });
  expect(bridge.cancel).toHaveBeenCalledExactlyOnceWith(id);
  expect(bridge.serviceRequest).toHaveBeenCalledOnce();
});
