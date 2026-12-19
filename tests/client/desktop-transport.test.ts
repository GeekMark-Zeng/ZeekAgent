import { randomUUID, createHash } from "node:crypto";
import {
  createServer,
  type IncomingMessage,
  type ServerResponse,
} from "node:http";
import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { Socket } from "node:net";
import { afterEach, expect, it } from "vitest";
import { CoreClient } from "../../apps/desktop/transport/http";
import { browserExecutionChannel, pairBrowser } from "../../apps/desktop/browser/execution-channel";
import {
  prepareRequest,
  validateEndpoint,
} from "../../apps/desktop/transport/contract";
import { SseDecoder } from "../../apps/desktop/transport/sse";
import { networkError } from "../../apps/desktop/transport/errors";
import { createDirectTransport } from "../../apps/desktop/transport/service";
import type { ServiceRequest } from "../../packages/client-sdk/protocol";

const cleanup: (() => Promise<unknown>)[] = [];
afterEach(async () => {
  for (const dispose of cleanup.splice(0).reverse()) await dispose();
});
async function coreServer(
  handler: (req: IncomingMessage, res: ServerResponse) => void,
) {
  const service = createServer(handler);
  await new Promise<void>((resolve) => service.listen(0, "127.0.0.1", resolve));
  cleanup.push(
    () =>
      new Promise<void>((resolve) => {
        service.closeAllConnections();
        service.close(() => resolve());
      }),
  );
  const client = new CoreClient(`http://127.0.0.1:${(service.address() as { port: number }).port}`);
  cleanup.push(async () => client.close());
  return client;
}
async function server(handler: (req: IncomingMessage, res: ServerResponse) => void) {
  return createDirectTransport(await coreServer(handler));
}
const request = (
  operation: ServiceRequest["operation"] = "getHealth",
): ServiceRequest => ({
  request_id: randomUUID(),
  operation,
  path: {},
  query: {},
  headers: {},
});
const json = (res: ServerResponse, value: unknown, status = 200) => {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(value));
};

it("keeps a browser host unavailable when the service omits the pairing epoch", async () => {
  const client = await coreServer((_req, res) => json(res, { host_id: "unconfirmed" }));
  await expect(pairBrowser(client, "test-pair", {}, new AbortController().signal)).rejects.toThrow(/epoch/i);
});

it("requires an explicit boolean acknowledgement before another browser action", async () => {
  const client = await coreServer((req, res) => {
    if (req.url === "/api/v1/browser-hosts/register") {
      const epoch = "a".repeat(48);
      json(res, { epoch, host_id: epoch });
    } else json(res, { continue: "false" });
  });
  const signal = new AbortController().signal;
  const pair = await pairBrowser(client, "test-pair", {}, signal);
  const channel = browserExecutionChannel(pair, "b".repeat(48), signal);
  await expect(channel.report("intent", { index: 0 })).rejects.toMatchObject({ status: 409 });
});

it("keeps a one-shot browser claim off a previously idle connection", async () => {
  let idle: Socket | undefined;
  let claim: Socket | undefined;
  const client = await coreServer((req, res) => {
    req.resume();
    if (req.url?.endsWith("/register")) {
      idle = req.socket;
      json(res, { epoch: "a".repeat(48) });
    } else {
      claim = req.socket;
      json(res, { execution_id: "b".repeat(48), owner: {}, scenario: {} });
    }
  });
  const signal = new AbortController().signal;
  const pair = await pairBrowser(client, "test-pair", {}, signal);
  await browserExecutionChannel(pair, "b".repeat(48), signal).claim();
  expect(claim).toBeDefined();
  expect(claim).not.toBe(idle);
});

it("reports a lost claim reply with the same attempt identity without replaying the claim", async () => {
  const calls: string[] = [];
  const attempts: unknown[] = [];
  const client = await coreServer((req, res) => {
    const name = req.url?.split("/").pop() || "";
    calls.push(name);
    attempts.push(req.headers["x-zeek-browser-claim"]);
    req.resume();
    if (name === "claims") req.once("end", () => req.socket.destroy());
    else json(res, { continue: true });
  });
  const pair = { client, epoch: "a".repeat(48), key: "test-pair" };
  const channel = browserExecutionChannel(pair, "b".repeat(48), new AbortController().signal);
  await expect(channel.claim()).rejects.toBeDefined();
  expect(calls).toEqual(["claims", "claim-failure"]);
  expect(attempts[0]).toMatch(/^[a-f0-9]{32}$/);
  expect(attempts[1]).toBe(attempts[0]);
});

it("preserves the failure receipt without repeating an interrupted application write", async () => {
  const calls: string[] = [];
  let arrived!: () => void;
  const admitted = new Promise<void>(resolve => { arrived = resolve; });
  const client = await coreServer((req, res) => {
    const operation = req.url?.split("/").pop() || "";
    calls.push(operation);
    if (operation === "application") {
      req.resume();
      req.once("end", arrived);
    } else {
      json(res, { continue: true });
    }
  });
  const channel = browserExecutionChannel(
    { client, key: "local-test", epoch: "e".repeat(48) }, "b".repeat(48), new AbortController().signal,
  );
  const write = { id: randomUUID(), method: "POST", path: "/orders" };
  const interrupted = expect(channel.application(write)).rejects.toMatchObject({ detail: { code: "client_cancelled" } });
  await admitted;
  channel.closePageAccess();
  await interrupted;
  await expect(channel.application(write)).rejects.toThrow();
  await expect(channel.report("fatal", { error: "Page closed" })).resolves.toEqual({ continue: true });
  expect(calls).toEqual(["application", "reports"]);
});
const signal = () => new AbortController().signal;

it("rejects remote targets, credentials and non-origin URLs", () => {
  for (const url of [
    "https://example.com",
    "http://a:b@localhost",
    "file:///tmp",
    "http://localhost/path",
    "http://localhost/?x=1",
    "http://localhost/#x",
    "http://localhost.evil",
  ])
    expect(() => validateEndpoint(url)).toThrow();
  for (const url of [
    "http://127.0.0.1:8765",
    "https://localhost",
    "http://[::1]:8765",
  ])
    expect(validateEndpoint(url).pathname).toBe("/");
});

it("encodes resource identities and refuses unlisted headers and relative segments", () => {
  const base = validateEndpoint("http://localhost:8765");
  const input = { ...request("getSession"), path: { session_id: "a/b ?#" } };
  expect(prepareRequest(base, input).url.pathname).toBe(
    "/api/v1/sessions/a%2Fb%20%3F%23",
  );
  expect(() =>
    prepareRequest(base, { ...input, headers: { Authorization: "secret" } }),
  ).toThrow("Unexpected");
  expect(() =>
    prepareRequest(base, { ...input, path: { session_id: ".." } }),
  ).toThrow("Relative");
  expect(() =>
    prepareRequest(base, {
      ...request("patchSession"),
      path: { session_id: "s" },
      body: { title: "new" },
    }),
  ).toThrow("If-Match");
});

it("validates request bodies in the host before contacting the service", async () => {
  let calls = 0;
  const client = await server((_req, res) => {
    calls++;
    json(res, {});
  });
  await expect(
    client.request(
      {
        ...request("patchSession"),
        path: { session_id: "s" },
        headers: { "If-Match": '"1"' },
        body: { permission_level: "invented" },
      },
      signal(),
    ),
  ).rejects.toMatchObject({ detail: { code: "invalid_body" } });
  expect(calls).toBe(0);
});

it("preserves write identity, version and conflict details without replaying", async () => {
  const calls: IncomingMessage[] = [];
  const client = await server((req, res) => {
    calls.push(req);
    res.setHeader("x-request-id", "server-1");
    json(
      res,
      {
        error: {
          code: "version_conflict",
          message: "Changed",
          retryable: false,
        },
      },
      412,
    );
  });
  const input = {
    ...request("deleteSession"),
    path: { session_id: "s" },
    headers: { "If-Match": '"1"' },
  };
  await expect(client.request(input, signal())).rejects.toMatchObject({
    detail: { code: "version_conflict", status: 412, request_id: "server-1" },
  });
  expect(calls).toHaveLength(1);
  expect(calls[0].headers["if-match"]).toBe('"1"');
  expect(calls[0].headers["idempotency-key"]).toBe(input.request_id);
});

it("does not follow a redirect or consult environment proxies", async () => {
  const old = process.env.HTTP_PROXY;
  process.env.HTTP_PROXY = "http://127.0.0.1:1";
  try {
    let calls = 0;
    const client = await server((_req, res) => {
      calls++;
      res.writeHead(302, { location: "http://example.com" });
      res.end();
    });
    await expect(client.request(request(), signal())).rejects.toMatchObject({
      detail: { status: 302 },
    });
    expect(calls).toBe(1);
  } finally {
    if (old === undefined) delete process.env.HTTP_PROXY;
    else process.env.HTTP_PROXY = old;
  }
});

it("returns binary data and successful empty responses without inventing JSON", async () => {
  let call = 0;
  const client = await server((_req, res) => {
    if (call++ === 0) {
      res.setHeader("etag", '"9"');
      res.end(Buffer.from([0, 255, 1]));
    } else {
      res.writeHead(204);
      res.end();
    }
  });
  expect(await client.request(request(), signal())).toMatchObject({
    status: 200,
    headers: { etag: '"9"' },
    data: null,
    body_base64: "AP8B",
  });
  expect(await client.request(request(), signal())).toMatchObject({
    status: 204,
    data: null,
  });
});

it("cancels only the transport and does not issue a server cancellation", async () => {
  const calls: string[] = [];
  const abort = new AbortController();
  const client = await server((req) => {
    calls.push(req.url!);
    abort.abort();
  });
  await expect(client.request(request(), abort.signal)).rejects.toMatchObject({
    detail: { code: "client_cancelled" },
  });
  expect(calls).toEqual(["/api/v1/health"]);
});

it("decodes fragmented UTF-8, BOM, CRLF, multiline data and partial frames", () => {
  const decoder = new SseDecoder();
  const bytes = Buffer.from(
    '\uFEFF: heartbeat\r\nid: signed\r\nretry: 700\r\ndata: {"text":"\u6d4b\u8bd5",\r\ndata: "n":1}\r\n\r\n',
  );
  const frames = [...bytes].flatMap((value) =>
    decoder.push(Uint8Array.of(value)),
  );
  expect(frames).toEqual([
    { data: '{"text":"\u6d4b\u8bd5",\n"n":1}', id: "signed", retry: 700 },
  ]);
  expect(decoder.push(Buffer.from("id: incomplete\ndata: {}\n"))).toEqual([]);
});

it("rejects malformed UTF-8 and oversized SSE frames", () => {
  expect(() =>
    new SseDecoder().push(Buffer.from([100, 97, 116, 97, 58, 255, 10])),
  ).toThrow("UTF-8");
  expect(() =>
    new SseDecoder().push(Buffer.alloc(4 * 1024 * 1024 + 1, 120)),
  ).toThrow("frame limit");
});

it("delivers a CR-terminated event before the next chunk arrives", () => {
  const decoder = new SseDecoder();
  expect(decoder.push(Buffer.from("id: first\rdata: one\r\r"))).toEqual([
    { id: "first", data: "one" },
  ]);
  expect(decoder.push(Buffer.from("\ndata: two\r\n\r"))).toEqual([
    { data: "two" },
  ]);
  expect(decoder.push(Buffer.from("\n"))).toEqual([]);
});

it("reconnects after filtered deltas with signed cursors, then requests snapshot recovery on 410", async () => {
  const observed: (string | undefined)[] = [];
  const client = await server((req, res) => {
    expect(
      new URL(req.url!, "http://localhost").searchParams.get("exclude_deltas"),
    ).toBe("true");
    observed.push(req.headers["last-event-id"] as string | undefined);
    if (observed.length === 1) {
      res.writeHead(200, { "content-type": "text/event-stream" });
      res.end(
        'id: signed-1\ndata: {"type":"message.delta","event_id":"business-id"}\n\n',
      );
    } else
      json(
        res,
        {
          error: {
            code: "cursor_expired",
            message: "Expired",
            retryable: false,
          },
        },
        410,
      );
  });
  const events: unknown[] = [];
  await client.subscribe(
    { subscription_id: randomUUID(), exclude_deltas: true },
    signal(),
    async (event) => {
      events.push(event);
      return true;
    },
  );
  expect(observed).toEqual([undefined, "signed-1"]);
  expect(events).not.toContainEqual(
    expect.objectContaining({ type: "stream_event" }),
  );
  expect(events.at(-1)).toMatchObject({
    type: "stream_state",
    state: "reset_required",
    error: { status: 410 },
  });
});

it("does not continue a stream when its consumer cannot acknowledge an event", async () => {
  let calls = 0;
  const client = await server((_req, res) => {
    calls++;
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.end(
      'id: c1\ndata: {"type":"run.status"}\n\nid: c2\ndata: {"type":"run.finished"}\n\n',
    );
  });
  const cursors: string[] = [];
  await client.subscribe(
    { subscription_id: randomUUID() },
    signal(),
    async (event) => {
      if (event.type !== "stream_event") return true;
      cursors.push(event.cursor);
      return false;
    },
  );
  expect(cursors).toEqual(["c1"]);
  expect(calls).toBe(1);
});

it("acknowledges a replay in bounded groups without losing order or the last filtered cursor", async () => {
  const reconnects: (string | undefined)[] = [];
  const client = await server((req, res) => {
    reconnects.push(req.headers["last-event-id"] as string | undefined);
    if (reconnects.length > 1) {
      json(res, { error: { code: "cursor_expired", message: "Expired", retryable: false } }, 410);
      return;
    }
    res.writeHead(200, { "content-type": "text/event-stream" });
    const frames = Array.from({ length: 35 }, (_, index) =>
      `id: signed-${index}\ndata: {"type":"run.status","sequence":${index}}\n\n`);
    frames.push('id: signed-tail\ndata: {"type":"message.delta"}\n\n');
    res.end(frames.join(""));
  });
  const subscription_id = randomUUID();
  const delivered: string[][] = [];
  await client.subscribe({ subscription_id, exclude_deltas: true }, signal(), async event => {
    if (event.type === "stream_event") delivered.push([event.cursor]);
    return true;
  }, async batch => {
    expect(batch.every(event => event.subscription_id === subscription_id)).toBe(true);
    delivered.push(batch.map(event => event.cursor));
    return true;
  });
  expect(delivered.flat()).toEqual(Array.from({ length: 35 }, (_, index) => "signed-" + index));
  expect(delivered.length).toBeLessThan(35);
  expect(delivered.every(group => group.length <= 16)).toBe(true);
  expect(reconnects).toEqual([undefined, "signed-tail"]);
});

it("does not read past an unacknowledged group or batch a large event with its neighbours", async () => {
  let requests = 0;
  const client = await server((_req, res) => {
    requests++;
    res.writeHead(200, { "content-type": "text/event-stream" });
    const frame = (id: string, data = "") =>
      `id: ${id}\ndata: {"type":"run.status","payload":{"note":"${data}"}}\n\n`;
    res.end(frame("large", "x".repeat(65536)) +
      Array.from({ length: 48 }, (_, index) => frame(String(index))).join(""));
  });
  const accepted: string[] = [];
  const rejected: string[][] = [];
  await client.subscribe({ subscription_id: randomUUID(), exclude_deltas: true }, signal(), async event => {
    if (event.type === "stream_event") accepted.push(event.cursor);
    return event.type !== "stream_state" || event.state !== "reconnecting";
  }, async batch => {
    rejected.push(batch.map(event => event.cursor));
    return false;
  });
  expect(accepted[0]).toBe("large");
  expect(rejected).toHaveLength(1);
  expect(rejected[0]).toEqual(Array.from({ length: 16 }, (_, index) => String(accepted.length - 1 + index)));
  expect(requests).toBe(1);
});

it("delivers the valid replay prefix before reporting a malformed later frame", async () => {
  const client = await server((_req, res) => {
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.end('id: a\ndata: {"type":"run.status"}\n\nid: b\ndata: {"type":"run.finished"}\n\n' +
      'id: broken\ndata: {\n\nid: d\ndata: {"type":"run.status"}\n\n');
  });
  const seen: string[] = [];
  await client.subscribe({ subscription_id: randomUUID(), exclude_deltas: true }, signal(), async event => {
    if (event.type === "stream_event") seen.push(event.cursor);
    if (event.type === "stream_state") seen.push(event.error?.code ?? event.state);
    return true;
  }, async batch => {
    seen.push(...batch.map(event => event.cursor));
    return true;
  });
  expect(seen).toEqual(["connected", "a", "b", "invalid_sse"]);
});

it("retains per-event backpressure on scoped run subscriptions even when the client supports batches", async () => {
  const client = await server((_req, res) => {
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.end('id: a\ndata: {"type":"run.status"}\n\nid: b\ndata: {"type":"run.finished"}\n\n');
  });
  const calls: string[] = [];
  await client.subscribe({ subscription_id: randomUUID(), run_id: "review", exclude_deltas: true },
    signal(), async event => {
      if (event.type !== "stream_event") return true;
      calls.push(event.cursor);
      return false;
    }, async () => {
      calls.push("batch");
      return false;
    });
  expect(calls).toEqual(["a"]);
});

async function directory() {
  const root = await mkdtemp(join(tmpdir(), "studio-transport-"));
  cleanup.push(() => rm(root, { recursive: true, force: true }));
  return root;
}
it("subscribes to workspace files without replaying a run cursor on reconnect", async () => {
  const observed: { url: string | undefined; cursor: string | undefined }[] =
    [];
  const client = await server((req, res) => {
    observed.push({
      url: req.url,
      cursor: req.headers["last-event-id"] as string | undefined,
    });
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.end(
      'id: ephemeral\ndata: {"type":"workspace.watch_ready","payload":{"workspace_id":"workspace"}}\n\n',
    );
  });
  await client.subscribe(
    { subscription_id: randomUUID(), workspace_id: "workspace" },
    signal(),
    async (event) => event.type !== "stream_event" || observed.length < 2,
  );
  expect(observed).toEqual([
    { url: "/api/v1/workspaces/workspace/file-events", cursor: undefined },
    { url: "/api/v1/workspaces/workspace/file-events", cursor: undefined },
  ]);
});
it("uploads actual bytes and multipart metadata through a streamed file", async () => {
  const root = await directory();
  const path = join(root, "sample.txt");
  await writeFile(path, "actual file bytes");
  let received = "";
  let identity: unknown;
  const client = await server((req, res) => {
    identity = req.headers["idempotency-key"];
    req.setEncoding("utf8");
    req.on("data", (chunk) => (received += chunk));
    req.on("end", () => json(res, { id: "artifact" }, 201));
  });
  const id = randomUUID();
  const result = await client.upload(
    { id, path, purpose: "message", sessionId: "session" },
    signal(),
    async () => true,
  );
  expect(result.status).toBe(201);
  expect(identity).toBe(id);
  for (const value of [
    "actual file bytes",
    'name="purpose"',
    "message",
    'name="session_id"',
    "session",
    'filename="sample.txt"',
  ])
    expect(received).toContain(value);
});

it("releases the upload source when the service rejects the request before reading the whole body", async () => {
  let uploadConnection!: Socket;
  const client = await coreServer((req, res) => {
    uploadConnection = req.socket;
    json(res, { error: { code: "artifact_too_large", message: "Too large." } }, 413);
  });
  let resumeReading!: () => void;
  const resumed = new Promise<void>(resolve => { resumeReading = resolve; });
  let released = false;
  let exhausted = false;
  async function* content() {
    try {
      yield Buffer.from("first part");
      await resumed;
      yield Buffer.from("remaining part");
      exhausted = true;
    } finally {
      released = true;
    }
  }
  try {
    const response = await client.open(new URL("/api/v1/artifacts", client.endpoint), {
      method: "POST", body: content(), signal: signal(),
      headers: { "content-length": String(Buffer.byteLength("first partremaining part")) },
    });
    await expect(client.decode(response)).rejects.toMatchObject({
      detail: { code: "artifact_too_large", status: 413 },
    });
  } finally {
    resumeReading();
  }
  await new Promise<void>(resolve => setImmediate(resolve));
  expect(released).toBe(true);
  expect(exhausted).toBe(false);
  await expect.poll(() => uploadConnection.destroyed).toBe(true);
});

it("reports a refused socket permission as a connection problem", () => {
  const denied = Object.assign(new Error("Access denied"), {
    code: "EACCES",
    syscall: "connect",
  });
  expect(networkError(denied).detail).toMatchObject({
    code: "connection_failed",
    retryable: false,
    details: { reason: "EACCES", connect: true },
  });
});

it.each(["upload", "download"])(
  "reports a missing local path at the start of %s",
  async (kind) => {
    const root = await directory();
    const path = join(root, "missing-directory", "artifact.txt");
    const client = await server((_req, res) =>
      json(res, {
        status: "ready",
        byte_length: 0,
        digest: `sha256:${createHash("sha256").digest("hex")}`,
      }),
    );
    const result =
      kind === "upload"
        ? client.upload(
            { id: randomUUID(), purpose: "message", path },
            signal(),
            async () => true,
          )
        : client.download(
            { id: randomUUID(), artifactId: "a1", destination: path },
            signal(),
            async () => true,
          );
    await expect(result).rejects.toMatchObject({
      detail: { code: "file_error", details: { reason: "ENOENT" } },
    });
    expect(await readdir(root)).toEqual([]);
  },
);

it("keeps the original destination and removes temporary files after digest mismatch", async () => {
  const root = await directory();
  const destination = join(root, "artifact.txt");
  await writeFile(destination, "original");
  const client = await server((req, res) =>
    req.url?.endsWith("/content")
      ? res.end("bad")
      : json(res, {
          status: "ready",
          byte_length: 3,
          digest: `sha256:${"0".repeat(64)}`,
        }),
  );
  await expect(
    client.download(
      { id: randomUUID(), artifactId: "a1", destination },
      signal(),
      async () => true,
    ),
  ).rejects.toMatchObject({ detail: { code: "artifact_integrity" } });
  expect(await readFile(destination, "utf8")).toBe("original");
  expect(await readdir(root)).toEqual(["artifact.txt"]);
});

it("atomically replaces a verified download and retains the exact bytes", async () => {
  const root = await directory();
  const destination = join(root, "artifact.txt");
  await writeFile(destination, "original");
  const content = Buffer.from("downloaded\n");
  const digest = `sha256:${createHash("sha256").update(content).digest("hex")}`;
  const client = await server((req, res) =>
    req.url?.endsWith("/content")
      ? res.end(content)
      : json(res, { status: "ready", byte_length: content.length, digest }),
  );
  expect(
    await client.download(
      { id: randomUUID(), artifactId: "a1", destination },
      signal(),
      async () => true,
    ),
  ).toBe(content.length);
  expect(await readFile(destination)).toEqual(content);
  expect(await readdir(root)).toEqual(["artifact.txt"]);
});
