import { spawn, type ChildProcess } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join, resolve, sep } from "node:path";
import { build } from "esbuild";
import { expect, it } from "vitest";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "opens real user browser tabs with navigation, isolated privileges and service denial",
  async () => {
    const temporary = resolve(".dev/studio-client/tmp/browser-tabs-live");
    await mkdir(temporary, { recursive: true });
    const root = await mkdtemp(join(temporary, "run-"));
    if (!root.startsWith(temporary + sep))
      throw new Error("Browser fixture escaped its root.");
    let child: ChildProcess | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const entry = join(root, "app.cjs");
      await build({
        entryPoints: ["tests/client/helpers/browser-tabs-app.ts"],
        outfile: entry,
        bundle: true,
        platform: "node",
        format: "cjs",
        external: ["electron"],
        logLevel: "silent",
      });
      const env = { ...process.env };
      delete env.ELECTRON_RUN_AS_NODE;
      child = spawn(
        resolve("node_modules/electron/dist/electron.exe"),
        [entry, root, "--force-device-scale-factor=1.5"],
        {
          windowsHide: true,
          stdio: ["ignore", "ignore", "pipe"],
          env,
        },
      );
      let errors = "";
      child.stderr?.on("data", (chunk) => {
        errors += chunk.toString();
      });
      const exited = once(child, "exit");
      timer = setTimeout(() => child?.kill(), 35000);
      const [code] = await exited;
      const result = JSON.parse(
        await readFile(join(root, "result.json"), "utf8"),
      );
      const report = resolve(".dev/studio-client/reports/browser-tabs-live");
      await mkdir(report, { recursive: true });
      await writeFile(
        join(report, "result.json"),
        JSON.stringify(result, null, 2),
      );
      expect(result.error, JSON.stringify(result)).toBeUndefined();
      expect(code, errors).toBe(0);
      expect(result).toMatchObject({
        deviceScale: 1.5,
        placements: [
          { x: 37, y: 49, width: 320, height: 180 },
          { x: 49, y: 65, width: 480, height: 270 },
          { x: 31, y: 41, width: 240, height: 135 },
        ],
        outsideHidden: true,
        sandboxed: true,
        node: "undefined:undefined:undefined",
        tabs: 2,
        blockedRequests: 0,
        remaining: 0,
        studioAlive: true,
      });
    } finally {
      if (timer) clearTimeout(timer);
      if (child && child.exitCode === null) {
        child.kill();
        await once(child, "exit");
      }
      await rm(root, {
        recursive: true,
        force: true,
        maxRetries: 5,
        retryDelay: 100,
      });
    }
  },
  45000,
);
