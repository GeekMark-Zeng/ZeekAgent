import { fork, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { build } from "esbuild";
import { expect, it } from "vitest";

it.runIf(process.env.STUDIO_LOAD_TEST === "1")(
  "keeps control and ordered streams responsive under desktop load",
  async () => {
    const temporary = resolve(".dev/studio-client/tmp/concurrency");
    await mkdir(temporary, { recursive: true });
    const root = await mkdtemp(join(temporary, "desktop-"));
    const service = fork(resolve("tests/client/helpers/concurrency-server.mjs"), [], {
      silent: true,
    });
    let electron: ReturnType<typeof spawn> | undefined;
    let watchdog: ReturnType<typeof setTimeout> | undefined;
    try {
      const message = await once(service, "message", {
        signal: AbortSignal.timeout(10000),
      });
      const { port } = message[0] as { port: number };
      await build({
        entryPoints: ["tests/client/helpers/concurrency-probe.ts"],
        outfile: join(root, "probe.cjs"),
        platform: "node",
        format: "cjs",
        bundle: true,
        external: ["electron"],
        logLevel: "silent",
      });
      const env: NodeJS.ProcessEnv = {
        ...process.env,
        LOAD_ROOT: root,
        LOAD_ENDPOINT: `http://127.0.0.1:${port}`,
        LOAD_PRELOAD: resolve("dist-desktop/preload.cjs"),
      };
      delete env.ELECTRON_RUN_AS_NODE;
      electron = spawn(
        resolve("node_modules/electron/dist/electron.exe"),
        [join(root, "probe.cjs")],
        { env, stdio: "pipe", windowsHide: true },
      );
      let errors = "";
      electron.stderr?.on("data", (data) => {
        errors += data.toString();
      });
      electron.stdout?.resume();
      watchdog = setTimeout(() => electron?.kill(), 60000);
      const [exit] = await once(electron, "exit");
      expect(exit, errors).toBe(0);
      const report = JSON.parse(
        await readFile(join(root, "result.json"), "utf8"),
      );
      const reports = resolve(
        ".dev/studio-client/reports/concurrency-2026-11-06",
      );
      await mkdir(reports, { recursive: true });
      const label = process.env.STUDIO_LOAD_LABEL || "latest";
      if (!/^[a-z0-9-]+$/.test(label)) throw new Error("Invalid report label");
      await writeFile(
        join(reports, `desktop-${label}.json`),
        JSON.stringify(report, null, 2),
      );
      expect(report.error, JSON.stringify(report)).toBeUndefined();
      expect(report.errors).toEqual([]);
      expect(report.nodeAccess).toBe("undefined:undefined");
      expect(report.ordered).toBe(true);
      expect(report.streams).toBe(
        process.env.STUDIO_LOAD_STRESS === "1" ? 11 : 6,
      );
      expect(report.received).toBeGreaterThan(500);
      expect(report.controlCount).toBeGreaterThan(20);
      if (process.env.STUDIO_LOAD_ENFORCE === "1") {
        expect(report.times.control.p95).toBeLessThan(250);
        expect(report.times.window.p95).toBeLessThan(100);
        expect(report.times.events.p95).toBeLessThan(250);
        expect(report.loop.p95).toBeLessThan(50);
        expect(report.loop.max).toBeLessThan(250);
      }
    } finally {
      clearTimeout(watchdog);
      if (electron && electron.exitCode === null) electron.kill();
      if (service.exitCode === null && service.signalCode === null) {
        if (service.connected) service.disconnect();
        await once(service, "exit", {
          signal: AbortSignal.timeout(5000),
        }).catch(() => service.kill());
      }
      if (!root.startsWith(temporary + "\\"))
        throw new Error("Unsafe probe cleanup");
      await rm(root, {
        recursive: true,
        force: true,
        maxRetries: 6,
        retryDelay: 250,
      });
    }
  },
  90000,
);
