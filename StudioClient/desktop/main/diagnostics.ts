import { appendFile, mkdir, rename, rm, stat } from "node:fs/promises";
import { dirname } from "node:path";

export function sanitize(value: unknown): unknown {
  if (typeof value === "string")
    return value
      .slice(0, 65536)
      .replace(/(bearer\s+)[^\s"']+/gi, "$1[redacted]")
      .replace(
        /((?:api[_-]?key|access[_-]?token|authorization|password|secret)["']?\s*[:=]\s*["']?)[^\s"',;&}]+/gi,
        "$1[redacted]",
      )
      .replace(/(https?:\/\/)[^\s/@:]+:[^\s/@]+@/g, "$1[redacted]@");
  if (Array.isArray(value)) return value.map(sanitize);
  if (value && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value).map(([key, child]) => [
        key,
        /^(authorization|password|secret|api_key|access_token)$/i.test(key)
          ? "[redacted]"
          : sanitize(child),
      ]),
    );
  return value;
}

export class DiagnosticLog {
  private pending = Promise.resolve();
  constructor(
    readonly path: string,
    private maxBytes = 4 * 1024 * 1024,
  ) {}
  record(event: string, fields: unknown = {}) {
    const encoded =
      JSON.stringify({
        timestamp_ms: Date.now(),
        pid: process.pid,
        event,
        fields: sanitize(fields),
      }) + "\n";
    this.pending = this.pending
      .catch(() => {})
      .then(async () => {
        await mkdir(dirname(this.path), { recursive: true });
        const size = (await stat(this.path).catch(() => null))?.size ?? 0;
        if (size + Buffer.byteLength(encoded) > this.maxBytes) {
          await rm(`${this.path}.2`, { force: true });
          await rename(`${this.path}.1`, `${this.path}.2`).catch(() => {});
          await rename(this.path, `${this.path}.1`).catch(() => {});
        }
        await appendFile(this.path, encoded);
      });
    void this.pending.catch(() => {});
  }
  async measure<T>(event: string, operation: () => T | Promise<T>): Promise<T> {
    const started = performance.now();
    try {
      return await operation();
    } finally {
      this.record(event, {
        elapsed_ms: Math.round((performance.now() - started) * 100) / 100,
      });
    }
  }
  async flush() {
    await this.pending.catch(() => {});
  }
}
