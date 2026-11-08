import { EventEmitter } from "node:events";
import { createRequire } from "node:module";
import { afterEach, expect, it, vi } from "vitest";

afterEach(() => vi.unstubAllGlobals());

const adapter = createRequire(import.meta.url)(
  "../../CoreService/src/builtin/browser_sdk/electron.cjs",
);

it("rejects application-wide CDP commands and target or session identities outside the owned page", async () => {
  vi.stubGlobal("process", {
    ...process,
    versions: { ...process.versions, electron: "45.0.0" },
  });
  const received: {
    id: number;
    result?: unknown;
    error?: { message: string };
  }[] = [];
  const debuggerApi = Object.assign(new EventEmitter(), {
    attach: () => {},
    isAttached: () => true,
    detach: () => {},
    sendCommand: async (method: string) =>
      method === "Target.getTargetInfo"
        ? { targetInfo: { targetId: "owned" } }
        : { allowed: true },
  });
  const contents = Object.assign(new EventEmitter(), {
    loadURL: async () => {},
    debugger: debuggerApi,
    isDestroyed: () => false,
  });
  contents.on("-run-dialog", () => {});
  let transport: {
    send(message: unknown): Promise<void>;
    onmessage?: (message: unknown) => void;
  };
  await adapter.connect({
    contents,
    chromium: {
      connectOverCDP: async (value: typeof transport) => {
        transport = value;
        transport.onmessage = (message) => received.push(message as never);
        return { contexts: () => [{ pages: () => [{}] }] };
      },
    },
  });
  for (const [id, method, sessionId, params] of [
    [1, "Browser.close", undefined, {}],
    [2, "Target.attachToTarget", undefined, { targetId: "studio" }],
    [3, "Target.getTargetInfo", undefined, { targetId: "studio" }],
    [4, "Runtime.evaluate", "forged-child", { expression: "1" }],
  ] as const)
    await transport!.send({ id, method, sessionId, params });
  expect(
    received.filter((message) => message.error).map((message) => message.id),
  ).toEqual([1, 2, 3, 4]);
  await transport!.send({
    id: 5,
    method: "Runtime.evaluate",
    sessionId: "owned-page",
    params: { expression: "1" },
  });
  expect(received.at(-1)).toMatchObject({ id: 5, result: { allowed: true } });
});
