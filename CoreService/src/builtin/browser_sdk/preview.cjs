// Serve only regular files from the fixed snapshot through the SDK routing API.
const fs = require("node:fs");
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

exports.default = async ({ page, readResource, root: providedRoot }) => {
  const root = providedRoot
    ? path.resolve(providedRoot)
    : readResource
      ? null
      : path.resolve(process.env.ZEEK_BROWSER_SNAPSHOT);
  await page.context().route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin || !["GET", "HEAD"].includes(request.method())) {
      return route.abort("blockedbyclient");
    }
    try {
      const key = decodeURIComponent(url.pathname).replace(/^\//, "");
      if (
        !key ||
        /[\\:\0]/.test(key) ||
        key
          .split("/")
          .some(
            (p) => !p || p === "." || p === ".." || p.toLowerCase() === ".git",
          )
      ) {
        return route.fulfill({ status: 403, body: "Invalid snapshot path" });
      }
      if (readResource) {
        return route.fulfill(await exports.resource(request.url(), request.method(), readResource));
      }
      const target = path.resolve(root, key);
      if (!target.startsWith(root + path.sep))
        return route.abort("blockedbyclient");
      const parts = key.split("/");
      for (let i = 1; i <= parts.length; i++) {
        if (
          fs.lstatSync(path.join(root, ...parts.slice(0, i))).isSymbolicLink()
        ) {
          return route.abort("blockedbyclient");
        }
      }
      const stat = fs.statSync(target);
      if (!stat.isFile() || stat.size > 16 * 1024 * 1024)
        return route.abort("blockedbyclient");
      const extension = path.extname(target).toLowerCase();
      let body = request.method() === "HEAD" ? Buffer.alloc(0) : fs.readFileSync(target);
      // WebKit's intercepted navigation drops the declared charset. Mark UTF-8 for
      // text document presentation only. Fetches and downloads keep the snapshot bytes.
      if (
        extension === ".txt" && request.isNavigationRequest() &&
        !isAscii(body) && isUtf8(body) && !body.subarray(0, 3).equals(utf8Signature)
      ) body = Buffer.concat([utf8Signature, body]);
      await route.fulfill({
        status: 200,
        contentType: mime[extension] || "application/octet-stream",
        headers: {
          "Cache-Control": "no-store",
          "X-Content-Type-Options": "nosniff",
        },
        body,
      });
    } catch {
      await route.fulfill({
        status: 404,
        body: "File absent from fixed snapshot",
      });
    }
  });
  await page.context().routeWebSocket("**/*", (socket) => socket.close());
};
