import { afterEach, describe, expect, it, vi } from "vitest";
import type { BridgeEvent } from "../src/bridge/protocol";
const runtime = vi.hoisted(() => ({
  invoke: vi.fn(),
  isTauri: vi.fn(() => true),
}));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: runtime.invoke,
  isTauri: runtime.isTauri,
  Channel: class {
    onmessage = (_event: BridgeEvent) => {};
  },
}));
import {
  request,
  subscribe,
  nativeRequest,
  configureConnection,
} from "../src/bridge/channel-client";
afterEach(() => {
  vi.clearAllMocks();
  runtime.isTauri.mockReturnValue(true);
});
describe("Tauri Channel bridge", () => {
  it("receives managed service identity and diagnostics only through Channel", async () => {
    runtime.invoke.mockImplementation(async (_command, args) => {
      args.onEvent.onmessage({
        type: "connection",
        request_id: args.requestId,
        endpoint: "http://127.0.0.1:43210/",
        mode: "managed",
        data_dir: "C:/studio/core",
        log_path: "C:/studio/core.log",
      });
      return { endpoint: "not-a-channel-result" };
    });
    const info = await configureConnection(undefined, "managed");
    expect(info).toMatchObject({
      endpoint: "http://127.0.0.1:43210/",
      mode: "managed",
      data_dir: "C:/studio/core",
    });
    expect(runtime.invoke).toHaveBeenCalledWith(
      "connection",
      expect.objectContaining({ endpoint: null, mode: "managed" }),
    );
  });
  it("resolves business data from Channel rather than invoke return values", async () => {
    runtime.invoke.mockImplementation(async (_command, args) => {
      queueMicrotask(() =>
        args.onEvent.onmessage({
          type: "response",
          request_id: args.requestId,
          response: {
            status: 200,
            headers: { etag: '"4"' },
            data: { status: "ready" },
          },
        }),
      );
      return { status: "not-business-data" };
    });
    const result = await request("getHealth");
    expect(result.data).toEqual({ status: "ready" });
    expect(result.headers.etag).toBe('"4"');
  });
  it("propagates conflict identity without retrying the request", async () => {
    runtime.invoke.mockImplementation(async (_command, args) =>
      queueMicrotask(() =>
        args.onEvent.onmessage({
          type: "error",
          request_id: args.requestId,
          error: {
            code: "version_conflict",
            message: "Changed",
            retryable: false,
            status: 412,
            request_id: "server-1",
          },
        }),
      ),
    );
    await expect(
      request("patchSession", {
        path: { session_id: "s1" },
        headers: { "If-Match": '"1"' },
        body: { title: "New" },
      }),
    ).rejects.toMatchObject({
      detail: { code: "version_conflict", request_id: "server-1", status: 412 },
    });
    expect(runtime.invoke).toHaveBeenCalledTimes(1);
  });
  it("refuses browser direct networking when Tauri is unavailable", async () => {
    runtime.isTauri.mockReturnValue(false);
    await expect(request("getHealth")).rejects.toMatchObject({
      detail: { code: "desktop_required" },
    });
    expect(runtime.invoke).not.toHaveBeenCalled();
  });
  it("closing a subscription only cancels the native subscription identity", () => {
    runtime.invoke.mockResolvedValue(undefined);
    const callback = vi.fn();
    const stop = subscribe({ run_id: "r1", after: "signed-cursor" }, callback);
    const args = runtime.invoke.mock.calls[0][1];
    stop();
    args.onEvent.onmessage({
      type: "stream_event",
      subscription_id: args.subscription.subscription_id,
      cursor: "late",
      event: {},
    });
    expect(callback).not.toHaveBeenCalled();
    expect(runtime.invoke).toHaveBeenLastCalledWith("cancel_request", {
      requestId: args.subscription.subscription_id,
    });
  });
  it("does not deliver a late IPC failure after a subscription has been closed", async () => {
    let failSubscription!: (reason: Error) => void;
    runtime.invoke.mockImplementation((command) =>
      command === "subscribe_events"
        ? new Promise((_resolve, reject) => {
            failSubscription = reject;
          })
        : Promise.resolve(),
    );
    const callback = vi.fn();
    const stop = subscribe({ run_id: "previous-run" }, callback);
    stop();
    failSubscription(new Error("Connection changed during subscription setup"));
    await Promise.resolve();
    expect(callback).not.toHaveBeenCalled();
  });
  it("keeps a stable request identity across explicit retries and reports transfer progress", async () => {
    const id = crypto.randomUUID();
    const progress = vi.fn();
    runtime.invoke.mockImplementation(async (_command, args) => {
      args.onEvent.onmessage({
        type: "transfer_progress",
        request_id: args.requestId,
        bytes: 3,
        total: 9,
      });
      args.onEvent.onmessage({
        type: "file_saved",
        request_id: args.requestId,
        path: "selected.txt",
        bytes: 9,
      });
    });
    const response = await nativeRequest(
      "download_file",
      { artifactId: "a1" },
      { requestId: id, onProgress: progress },
    );
    expect(progress).toHaveBeenCalledWith(3, 9);
    expect(response).toMatchObject({
      type: "file_saved",
      request_id: id,
      bytes: 9,
    });
  });
});
