import { randomUUID } from "node:crypto";
import { createServer } from "node:http";
import { afterEach, expect, it, vi } from "vitest";
import { ActivityRegistry } from "../../apps/desktop/ipc/activity";
import { CoreClient } from "../../apps/desktop/transport/http";
import { requestLane, transportCapacity } from "../../apps/desktop/transport/capacity";

const cleanups: (() => Promise<unknown>)[] = [];
afterEach(async () => {
  for (const cleanup of cleanups.splice(0).reverse()) await cleanup();
});

it("reuses a connection across sequential reads", async () => {
  let connections = 0;
  const service = createServer((_req, res) => {
    res.writeHead(200, { "content-type": "application/json" });
    res.end('{"ok":true}');
  });
  service.on("connection", () => {
    connections++;
  });
  await new Promise<void>((resolve) => service.listen(0, "127.0.0.1", resolve));
  cleanups.push(
    () =>
      new Promise((resolve) => {
        service.closeAllConnections();
        service.close(resolve);
      }),
  );
  const client = new CoreClient(
    `http://127.0.0.1:${(service.address() as { port: number }).port}`,
  );
  for (let i = 0; i < 6; i++) {
    const response = await client.request(
      {
        request_id: randomUUID(),
        operation: "getHealth",
        path: {},
        query: {},
        headers: {},
      },
      new AbortController().signal,
    );
    expect(response.data).toEqual({ ok: true });
  }
  expect(connections).toBe(1);
  client.close();
});

it("does not execute a cancelled queued request and drains remaining work in order", async () => {
  const registry = new ActivityRegistry();
  const busy = Array.from({ length: 32 }, () => {
    const id = randomUUID();
    return { id, ...registry.begin(id) };
  });
  const calls: number[] = [];
  const cancelled = randomUUID();
  const first = registry.run(cancelled, async () => {
    calls.push(1);
  });
  const second = registry.run(randomUUID(), async () => {
    calls.push(2);
  });
  const rejection = expect(first).rejects.toMatchObject({
    detail: { code: "client_cancelled" },
  });
  registry.cancel(cancelled);
  registry.finish(busy[0].id, busy[0].controller);
  await rejection;
  await second;
  expect(calls).toEqual([2]);
  for (const entry of busy) registry.finish(entry.id, entry.controller);
});

it("bounds the ordinary queue without occupying stream, transfer or control slots", async () => {
  const registry = new ActivityRegistry();
  let release!: () => void;
  const hold = new Promise<void>((resolve) => {
    release = resolve;
  });
  const calls = Array.from({ length: 160 }, () =>
    registry.run(randomUUID(), () => hold),
  );
  try {
    await expect(
      registry.run(randomUUID(), async () => "overflow"),
    ).rejects.toMatchObject({ detail: { code: "desktop_busy" } });
    for (const lane of ["stream", "transfer", "control"] as const) {
      await expect(
        registry.run(randomUUID(), async () => lane, lane),
      ).resolves.toBe(lane);
    }
  } finally {
    release();
    await Promise.all(calls);
  }
});

it("discards queued work and late results when a connection generation changes", async () => {
  const registry = new ActivityRegistry();
  let release!: () => void;
  const hold = new Promise<string>((resolve) => {
    release = () => resolve("stale");
  });
  let invoked = 0;
  const calls = Array.from({ length: 35 }, () =>
    registry.run(randomUUID(), async () => {
      invoked++;
      return await hold;
    }),
  );
  const settled = Promise.allSettled(calls);
  await Promise.resolve();
  registry.reset();
  release();
  expect((await settled).every((result) => result.status === "rejected")).toBe(
    true,
  );
  expect(invoked).toBe(32);
  await expect(registry.run(randomUUID(), async () => "current")).resolves.toBe(
    "current",
  );
});

it("expires only queued requests without executing their callbacks", async () => {
  vi.useFakeTimers();
  const registry = new ActivityRegistry();
  const callback = vi.fn(async () => "unexpected");
  const busy = Array.from({ length: 32 }, () => registry.begin(randomUUID()));
  const pending = registry.run(randomUUID(), callback);
  const rejection = expect(pending).rejects.toMatchObject({
    detail: { code: "desktop_busy" },
  });
  try {
    await vi.advanceTimersByTimeAsync(15001);
    await rejection;
    expect(callback).not.toHaveBeenCalled();
    expect(busy.every((entry) => !entry.controller.signal.aborted)).toBe(true);
  } finally {
    registry.reset();
    vi.useRealTimers();
  }
});

it("assigns control priority from registered operations rather than caller input", () => {
  expect(requestLane("cancelRun")).toBe("control");
  expect(requestLane("decideApproval")).toBe("control");
  expect(requestLane("updateHyperWorkspacePolicy")).toBe("control");
  expect(requestLane("updateHyperAgent")).toBe("control");
  expect(requestLane("getHyperWorkspacePolicy")).toBe("normal");
  expect(requestLane("listSessions")).toBe("normal");
  expect(transportCapacity.stream.queued).toBe(0);
});

it("keeps control requests admissible when the normal request lane is full", async () => {
  const registry = new ActivityRegistry();
  let release!: () => void;
  const hold = new Promise<void>((resolve) => {
    release = resolve;
  });
  const calls = Array.from({ length: 128 }, () =>
    registry.run(randomUUID(), () => hold),
  );
  try {
    await expect(
      registry.run(randomUUID(), async () => "cancelled", "control"),
    ).resolves.toBe("cancelled");
  } finally {
    release();
    await Promise.allSettled(calls);
  }
});
