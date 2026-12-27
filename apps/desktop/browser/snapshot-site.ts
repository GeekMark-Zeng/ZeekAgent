import type { Session } from "electron";
import { createServer, type IncomingMessage, type Server } from "node:http";
import { once } from "node:events";
import { randomBytes, randomUUID } from "node:crypto";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import blockedPorts from "../../../contracts/api/fetch-blocked-ports.json";

type Resource = (
  url: string,
  method: string,
) => Promise<{
  status: number;
  headers?: Record<string, string>;
  body: Uint8Array;
}>;
const previewOrigin = "https://preview.zeek.invalid/";
const blocked = new Set(blockedPorts);
const serviceMethods = new Set([
  "GET",
  "HEAD",
  "POST",
  "PUT",
  "PATCH",
  "DELETE",
]);
const maxBodyBytes = 1024 * 1024;
interface MountedApplication {
  mount: string;
  exchange(request: {
    id: string;
    method: string;
    path: string;
    port: number;
    contentType: string;
    body: Uint8Array;
  }): ReturnType<Resource>;
}

async function requestBody(request: IncomingMessage) {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > maxBodyBytes)
      throw new Error("The service request is too large.");
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, size);
}

async function stopListening(server: Server) {
  if (!server.listening) return;
  const stopped = new Promise<void>((resolve, reject) =>
    server.close((error) => (error ? reject(error) : resolve())),
  );
  server.closeAllConnections();
  await stopped;
}

async function bindSnapshot() {
  // Hold rejected ports until the OS picks another one. No candidate receives
  // a request handler or a lease until its origin is safe for Fetch.
  const candidates: Server[] = [];
  try {
    for (let attempt = 0; attempt < 8; attempt++) {
      const server = createServer();
      candidates.push(server);
      server.requestTimeout = 10000;
      server.headersTimeout = 10000;
      server.maxConnections = 32;
      await once(server.listen(0, "127.0.0.1"), "listening");
      const address = server.address();
      if (!address || typeof address === "string" || address.address !== "127.0.0.1")
        throw new Error("Invalid HTTP snapshot listener.");
      if (blocked.has(address.port)) continue;
      await Promise.all(candidates.slice(0, -1).map(stopListening));
      return { server, base: `http://127.0.0.1:${address.port}/` };
    }
    throw new Error("No Fetch-compatible HTTP snapshot port was available.");
  } catch (error) {
    await Promise.all(candidates.map(stopListening));
    throw error;
  }
}

// The page sees its real file/HTTP origin, but bytes still come only from its immutable snapshot.
export async function snapshotSite(
  ses: Session,
  mode: "preview" | "file" | "http",
  scratch: string,
  entry: string,
  resource: Resource,
  application?: MountedApplication,
) {
  if (
    application &&
    (mode !== "http" || !/^(?:\/[A-Za-z0-9_-]+)+$/.test(application.mount))
  )
    throw new Error(
      "A snapshot application requires a named mount on the owned HTTP site.",
    );
  const mounted = (url: URL) =>
    application &&
    (url.pathname === application.mount ||
      url.pathname.startsWith(application.mount + "/"));
  let server: Server | undefined;
  let base = previewOrigin;
  const key = randomBytes(32).toString("hex");
  const lease = new AbortController();
  const installed: string[] = [];
  let closing: Promise<void> | undefined;
  async function dispose() {
    lease.abort();
    const errors: unknown[] = [];
    for (const scheme of installed.splice(0)) {
      try {
        ses.protocol.unhandle(scheme);
      } catch (error) {
        errors.push(error);
      }
    }
    if (server) await stopListening(server);
    if (errors.length) throw new AggregateError(errors, "Could not release snapshot protocols.");
  }
  const close = () => {
    closing ??= dispose();
    return closing;
  };
  try {
    if (mode === "file") base = pathToFileURL(join(scratch, "site") + "/").href;
    if (mode === "http") {
      ({ server, base } = await bindSnapshot());
      server.on("request", async (request, response) => {
        if (lease.signal.aborted || request.headers["x-zeek-snapshot"] !== key) {
          response.writeHead(403).end("Snapshot lease required");
          return;
        }
        try {
          const url = new URL(request.url || "/", base);
          if (url.origin !== new URL(base).origin) {
            response.writeHead(403).end("Snapshot origin required");
            return;
          }
          const method = request.method || "GET";
          const service = mounted(url) ? application : undefined;
          if (
            service
              ? !serviceMethods.has(method)
              : !["GET", "HEAD"].includes(method)
          ) {
            response.writeHead(403).end("Method outside the owned snapshot");
            return;
          }
          const body = service ? await requestBody(request) : undefined;
          if (lease.signal.aborted) {
            response.writeHead(410).end("Snapshot closed");
            return;
          }
          const result = service && body
            ? await service.exchange({
                id: randomUUID(),
                method,
                path: url.pathname + url.search,
                port: Number(url.port),
                contentType: request.headers["content-type"] || "",
                body,
              })
            : await resource(
                previewOrigin + url.pathname.slice(1) + url.search,
                method,
              );
          response.writeHead(result.status, result.headers).end(result.body);
        } catch {
          response.writeHead(502).end("Snapshot resource unavailable");
        }
      });
    }
    const allows = (url: string) => !lease.signal.aborted && (url === "about:blank" || url.startsWith(base));
    for (const scheme of ["https", "http", "file"]) {
      ses.protocol.handle(scheme, async (request) => {
        if (lease.signal.aborted) return new Response("Snapshot closed", { status: 410 });
        if (
          !request.url.startsWith(base) ||
          !(mounted(new URL(request.url))
            ? serviceMethods.has(request.method)
            : ["GET", "HEAD"].includes(request.method))
        )
          return new Response("Outside the owned snapshot", { status: 403 });
        if (mode === "http") {
          // Only this trusted bridge knows the lease; other local clients cannot read the snapshot.
          const options: RequestInit & { duplex?: "half" } = {
            method: request.method,
            headers: {
              "x-zeek-snapshot": key,
              ...(request.headers.has("Content-Type") && {
                "Content-Type": request.headers.get("Content-Type")!,
              }),
            },
            redirect: "error",
            signal: AbortSignal.any([lease.signal, AbortSignal.timeout(10000)]),
          };
          if (request.body) {
            options.body = request.body;
            options.duplex = "half";
          }
          return fetch(request.url, options);
        }
        const result = await resource(
          previewOrigin + request.url.slice(base.length),
          request.method,
        );
        if (lease.signal.aborted) return new Response("Snapshot closed", { status: 410 });
        return new Response(new Uint8Array(result.body), {
          status: result.status,
          headers: result.headers,
        });
      });
      installed.push(scheme);
    }
    return {
      allows,
      entryUrl: base + entry.split("/").map(encodeURIComponent).join("/"),
      close,
    };
  } catch (error) {
    await close();
    throw error;
  }
}
