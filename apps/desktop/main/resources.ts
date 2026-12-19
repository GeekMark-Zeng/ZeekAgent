import { readFile, realpath, stat } from "node:fs/promises";
import { extname, isAbsolute, relative, resolve, sep } from "node:path";
import { failure } from "../transport/errors";

const mime: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".ttf": "font/ttf",
  ".jpg": "image/jpeg",
};
export const productionCsp =
  "default-src 'self'; connect-src 'none'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; script-src 'self'; object-src 'none'; base-uri 'self'; frame-src 'none'; frame-ancestors 'none'; form-action 'none'";

export async function resourcePath(root: string, input: string) {
  const url = new URL(input);
  if (
    url.protocol !== "studio:" ||
    url.hostname !== "app" ||
    url.port ||
    url.username ||
    url.password
  )
    throw failure("invalid_resource", "Invalid application resource.");
  const decoded = decodeURIComponent(url.pathname);
  if (
    decoded.includes("\0") ||
    decoded.includes("\\") ||
    decoded.split("/").includes("..")
  )
    throw failure("invalid_resource", "Invalid application resource path.");
  const base = await realpath(root);
  const file = await realpath(
    resolve(base, "." + (decoded === "/" ? "/index.html" : decoded)),
  );
  const difference = relative(base, file);
  if (
    difference === ".." ||
    difference.startsWith(".." + sep) ||
    isAbsolute(difference) ||
    !(await stat(file)).isFile()
  )
    throw failure(
      "invalid_resource",
      "Application resource is outside the package.",
    );
  return file;
}
export async function serveResource(
  root: string,
  request: Request,
): Promise<Response> {
  try {
    if (request.method !== "GET") return new Response(null, { status: 405 });
    const path = await resourcePath(root, request.url);
    const body = await readFile(path);
    return new Response(body, {
      headers: {
        "content-type":
          mime[extname(path).toLowerCase()] || "application/octet-stream",
        "content-security-policy": productionCsp,
        "x-content-type-options": "nosniff",
        "cache-control": "no-store",
      },
    });
  } catch {
    return new Response("Application resource unavailable.", {
      status: 404,
      headers: { "content-security-policy": productionCsp },
    });
  }
}
