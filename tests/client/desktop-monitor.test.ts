import { spawn } from "node:child_process";
import { readFile, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { desktopFixture, nativeRuntime } from "./helpers/native-runtime";
import { build } from "esbuild";
import { expect, it } from "vitest";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "a normal Electron exit is not held open by its independent monitor",
  async () => {
    const directory = await desktopFixture("studio-monitor");
    const bundle = join(directory, "monitor.cjs");
    const log = join(directory, "exit.log");
    await build({
      entryPoints: ["apps/desktop/main/process-monitor.ts"],
      outfile: bundle,
      platform: "node",
      format: "cjs",
      bundle: true,
    });
    const diagnostics = join(directory, "diagnostics.jsonl");
    const windowBundle = join(directory, "window.cjs");
    await build({
      entryPoints: ["apps/desktop/main/window.ts"],
      outfile: windowBundle,
      platform: "node",
      format: "cjs",
      bundle: true,
      external: ["electron"],
    });
    const script = `
    const { app } = require('electron');
    app.setPath("userData", ${JSON.stringify(join(directory, "profile"))});
    app.setPath("sessionData", app.getPath("userData"));
    const report = (event, fields) => require('node:fs').appendFileSync(
      ${JSON.stringify(diagnostics)}, JSON.stringify({ event, fields }) + '\\n');
    process.on('uncaughtException', error => report('exception', error.stack));
    app.whenReady().then(async () => {
      const { startProcessMonitor } = require(${JSON.stringify(bundle)});
      const monitor = startProcessMonitor(${JSON.stringify(nativeRuntime)}, ${JSON.stringify(log)}, report);
      await monitor.ready;
      const { createStudioWindow, closeStudioContents } = require(${JSON.stringify(windowBundle)});
      const window = createStudioWindow(${JSON.stringify(resolve("dist-desktop/preload.cjs"))}, ${JSON.stringify(resolve("apps/desktop/build-resources/icon.ico"))});
      let quitting = false;
      app.on('before-quit', event => {
        if (quitting) return;
        event.preventDefault(); quitting = true;
        monitor.shutdown().then(() => closeStudioContents(window)).then(() => {
          window.destroy(); app.exit(0);
        });
      });
      window.on('close', event => {
        if (!quitting) { event.preventDefault(); app.quit(); }
      });
      await window.studioContents.loadURL('about:blank');
      setTimeout(() => window.close(), 500);
    });
  `;
    const entry = join(directory, "desktop.cjs");
    await writeFile(entry, script);
    const child = spawn(
      resolve("node_modules/electron/dist/electron.exe"),
      [entry, `--user-data-dir=${join(directory, "profile")}`],
      { windowsHide: true, stdio: "ignore" },
    );
    const exited = new Promise<number | null>((resolve) =>
      child.once("exit", resolve),
    );
    const timer = new AbortController();
    const result = await Promise.race([
      exited,
      new Promise<string>((resolve) => {
        const timeout = setTimeout(() => resolve("still-running"), 8000);
        timer.signal.addEventListener("abort", () => clearTimeout(timeout));
      }),
    ]);
    timer.abort();
    try {
      expect(
        result,
        await readFile(diagnostics, "utf8").catch(() => "No diagnostics"),
      ).toBe(0);
      let evidence = "";
      for (let attempt = 0; attempt < 30; attempt++) {
        evidence = await readFile(log, "utf8").catch(() => "");
        if (evidence) break;
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      expect(
        evidence,
        await readFile(diagnostics, "utf8").catch(() => "No monitor stderr"),
      ).not.toBe("");
      expect(JSON.parse(evidence)).toMatchObject({
        pid: child.pid,
        exit_code: 0,
        shutdown_requested: true,
      });
    } finally {
      if (child.exitCode === null) child.kill();
      await exited;
      await new Promise((resolve) => setTimeout(resolve, 200));
      await rm(directory, { recursive: true, force: true });
    }
  },
  15000,
);
