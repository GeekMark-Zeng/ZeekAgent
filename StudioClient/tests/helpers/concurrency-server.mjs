import { createServer } from "node:http";

let connections = 0;
let requests = 0;
let bytes = 0;
let deltas = 0;
const streams = new Set();
const large = JSON.stringify({
  value: "x".repeat(
    (process.env.STUDIO_LOAD_STRESS === "1" ? 8 : 2) * 1024 * 1024,
  ),
});
const small = JSON.stringify({ value: "x".repeat(16 * 1024) });
const server = createServer((req, res) => {
  requests++;
  const url = new URL(req.url, "http://localhost");
  if (url.pathname.endsWith("/events")) {
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.flushHeaders();
    const stream = {
      res,
      scope: url.searchParams.get("run_id"),
      filtered: url.searchParams.get("exclude_deltas"),
      n: 0,
    };
    streams.add(stream);
    res.on("close", () => streams.delete(stream));
    return;
  }
  req.resume();
  req.on("end", () => {
    if (url.pathname === "/metrics") {
      res.end(JSON.stringify({ connections, requests, bytes, deltas }));
      return;
    }
    const payload = url.pathname.includes("/snapshot")
      ? large
      : url.pathname.includes("/health") || url.pathname.endsWith("/cancel")
        ? '{"ok":true}'
        : small;
    setTimeout(() => {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(payload);
      bytes += Buffer.byteLength(payload);
    }, 20);
  });
});
server.on("connection", () => {
  connections++;
});
const interval = setInterval(() => {
  for (const stream of streams) {
    if (stream.res.writableLength > 2 * 1024 * 1024) continue;
    const count = stream.scope ? 2 : 10;
    for (let i = 0; i < count; i++) {
      const n = ++stream.n;
      const type = n % 50 === 0 ? "run.status" : "message.delta";
      if (stream.filtered === "true" && type.endsWith(".delta")) continue;
      const data = JSON.stringify({
        sequence: n,
        type,
        timestamp: new Date().toISOString(),
        run_id: stream.scope || `run-${n % 5}`,
        payload: { text: "x".repeat(1024), sent: Date.now() },
      });
      const frame = `id: ${n}\nevent: ${type}\ndata: ${data}\n\n`;
      stream.res.write(frame);
      bytes += Buffer.byteLength(frame);
      if (type.endsWith(".delta")) deltas++;
    }
  }
}, 20);
server.listen(0, "127.0.0.1", () =>
  process.send?.({ port: server.address().port }),
);
process.on("disconnect", () => {
  clearInterval(interval);
  for (const { res } of streams) res.destroy();
  server.closeAllConnections();
  server.close(() => process.exit(0));
});
