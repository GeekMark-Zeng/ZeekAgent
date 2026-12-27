// Serve only regular files from the fixed snapshot through the SDK routing API.
const path = require("node:path");
const { isAscii, isUtf8 } = require("node:buffer");
const origin = "https://preview.zeek.invalid";
const utf8Signature = Buffer.from([0xef, 0xbb, 0xbf]);
const mime = {
  ".html": "text/html",
  ".txt": "text/plain; charset=utf-8",
  ".js": "text/javascript",
  ".mjs": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".wasm": "application/wasm",
  ".mp3": "audio/mpeg",
  ".wav": "audio/wav",
  ".ogg": "audio/ogg",
};

exports.resource = async function resource(urlText, method, readResource) {
  const url = new URL(urlText);
  if (url.origin !== origin || !["GET", "HEAD"].includes(method))
    return { status: 403, body: Buffer.from("Network denied") };
  try {
    const key = decodeURIComponent(url.pathname).replace(/^\//, "");
    if (!key || /[\\:\0]/.test(key) || key.split("/").some(
      (part) => !part || part === "." || part === ".." || part.toLowerCase() === ".git",
    )) return { status: 403, body: Buffer.from("Invalid snapshot path") };
    const bytes = await readResource(key);
    return {
      status: 200,
      headers: {
        "Content-Type": mime[path.extname(key).toLowerCase()] || "application/octet-stream",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
      body: method === "HEAD" ? Buffer.alloc(0) : bytes,
    };
  } catch {
    return { status: 404, body: Buffer.from("File absent from fixed snapshot") };
  }
};

// WebKit has no file fallback. Every resource is served by the owner from
// the declared snapshot, including requests made by a subframe or a worker.
exports.default = async ({ page, readResource }) => {
  await page.context().route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin || !["GET", "HEAD"].includes(request.method()))
      return route.abort("blockedbyclient");
    const result = await exports.resource(request.url(), request.method(), readResource);
    // WebKit drops the declared charset on intercepted text navigations. Keep
    // original bytes for fetches, and mark UTF-8 only when presenting a document.
    const body = result.body;
    if (result.status === 200 && request.isNavigationRequest() &&
        result.headers["Content-Type"] === mime[".txt"] &&
        !isAscii(body) && isUtf8(body) && !body.subarray(0, 3).equals(utf8Signature))
      result.body = Buffer.concat([utf8Signature, body]);
    return route.fulfill(result);
  });
  await page.context().routeWebSocket("**/*", (socket) => socket.close());
};
