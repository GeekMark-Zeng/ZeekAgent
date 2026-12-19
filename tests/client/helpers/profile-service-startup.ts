import { mkdtemp, mkdir, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { performance } from "node:perf_hooks";
import { ServiceManager } from "../../../apps/desktop/service/manager";
import { DiagnosticLog } from "../../../apps/desktop/main/diagnostics";
import { createDirectTransport } from "../../../apps/desktop/transport/service";
import { CoreClient } from "../../../apps/desktop/transport/http";
import { randomUUID } from "node:crypto";

async function main() {
  const base = resolve(".dev/studio-client/tmp/service-startup");
  await mkdir(base, { recursive: true });
  const root = await mkdtemp(join(base, "sample-"));
  const paths = {
    runtime: resolve("desktop-resources/core-runtime"),
    dataDir: join(root, "data"),
    logPath: join(root, "core.log"),
    configPath: join(root, "connection.json"),
    diagnosticPath: join(root, "desktop.log"),
    userData: join(root, "electron"),
  };
  process.env.ZEEK_USER_HOME = join(root, "home");
  const samples = [];
  for (let i = 0; i < 3; i++) {
    const log = new DiagnosticLog(paths.diagnosticPath);
    const manager = new ServiceManager(paths, log);
    const started = performance.now();
    try {
      const connected = await manager.connect();
      const ready = performance.now();
      const transport = createDirectTransport(
        new CoreClient(connected.endpoint),
      );
      try {
        const health = await transport.request(
          {
            request_id: randomUUID(),
            operation: "getHealth",
            path: {},
            query: {},
            headers: {},
          },
          new AbortController().signal,
        );
        if (health.status !== 200)
          throw new Error("Service did not become healthy.");
        samples.push({
          cold: i === 0,
          readyMs: ready - started,
          healthyMs: performance.now() - started,
        });
      } finally {
        await transport.close();
      }
    } finally {
      await manager.shutdown();
      await log.flush();
    }
  }
  const label = process.env.STUDIO_STARTUP_LABEL || "current";
  if (!/^[a-z0-9-]+$/.test(label)) throw new Error("Invalid report label.");
  const reports = resolve(
    ".dev/studio-client/reports/startup-sdk-2026-11-07",
  );
  await mkdir(reports, { recursive: true });
  const data = {
    root,
    samples,
    diagnostics: (await readFile(paths.diagnosticPath, "utf8"))
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line)),
  };
  await writeFile(
    join(reports, `${label}.json`),
    JSON.stringify(data, null, 2),
  );
  console.log(JSON.stringify({ root, samples }));
}
void main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
