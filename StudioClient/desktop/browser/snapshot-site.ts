import type { Session } from "electron";
import { createServer, type Server } from "node:http";
import { randomBytes } from "node:crypto";
import { pathToFileURL } from "node:url";
import { join } from "node:path";

type Resource = (
  url: string,
  method: string,
) => Promise<{
  status: number;
  headers?: Record<string, string>;
  body: Uint8Array;
}>;
const previewOrigin = "https://preview.zeek.invalid/";

// The page sees its real file/HTTP origin, but bytes still come only from its immutable snapshot.
export async function snapshotSite(
  ses: Session,
  mode: "preview" | "file" | "http",
  scratch: string,
  entry: string,
  resource: Resource,
) {
  let server: Server | undefined;
  let base = previewOrigin;
  const key = randomBytes(32).toString("hex");
  const close = async () => {
    if (!server?.listening) return;
    const stopped = new Promise<void>((resolve, reject) =>
      server!.close((error) => (error ? reject(error) : resolve())),
    );
    server.closeAllConnections();
    await stopped;
  };
  try {
    if (mode === "file") base = pathToFileURL(join(scratch, "site") + "/").href;
    if (mode === "http") {
      server = createServer(async (request, response) => {
        if (request.headers["x-zeek-snapshot"] !== key) {
          response.writeHead(403).end("Snapshot lease required");
          return;
        }
        try {
          const url = new URL(request.url || "/", base);
          if (url.origin !== new URL(base).origin) {
            response.writeHead(403).end("Snapshot origin required");
            return;
          }
          const result = await resource(
            previewOrigin + url.pathname.slice(1) + url.search,
            request.method || "GET",
          );
          response.writeHead(result.status, result.headers).end(result.body);
        } catch {
          response.writeHead(502).end("Snapshot resource unavailable");
        }
      });
      server.requestTimeout = 10000;
      server.headersTimeout = 10000;
      server.maxConnections = 32;
      await new Promise<void>((resolve, reject) => {
        server!.once("error", reject);
        server!.listen(0, "127.0.0.1", resolve);
      });
      base = `http://127.0.0.1:${(server.address() as { port: number }).port}/`;
    }
    const allows = (url: string) =>
      url === "about:blank" || url.startsWith(base);
    for (const scheme of ["https", "http", "file"]) {
      ses.protocol.handle(scheme, async (request) => {
        if (
          !request.url.startsWith(base) ||
          !["GET", "HEAD"].includes(request.method)
        )
          return new Response("Outside the owned snapshot", { status: 403 });
        if (mode === "http") {
          // Only this trusted bridge knows the lease; other local clients cannot read the snapshot.
          return fetch(request.url, {
            method: request.method,
            headers: { "x-zeek-snapshot": key },
            redirect: "error",
            signal: AbortSignal.timeout(10000),
          });
        }
        const result = await resource(
          previewOrigin + request.url.slice(base.length),
          request.method,
        );
        return new Response(new Uint8Array(result.body), {
          status: result.status,
          headers: result.headers,
        });
      });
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
