// MCP's documented initialization hook serves only regular files from the fixed snapshot.
const fs = require("node:fs");
const path = require("node:path");
const origin = "https://preview.zeek.invalid";
const mime = {
  ".html": "text/html",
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

exports.default = async ({ page }) => {
  const root = path.resolve(process.env.ZEEK_BROWSER_SNAPSHOT);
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
      await route.fulfill({
        status: 200,
        contentType:
          mime[path.extname(target).toLowerCase()] ||
          "application/octet-stream",
        headers: {
          "Cache-Control": "no-store",
          "X-Content-Type-Options": "nosniff",
        },
        body:
          request.method() === "HEAD"
            ? Buffer.alloc(0)
            : fs.readFileSync(target),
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
