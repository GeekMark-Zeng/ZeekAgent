import { spawn, execFile } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";
import { expect, it } from "vitest";
import manifest from "../package.json";

const execute = promisify(execFile);

it.runIf(process.platform === "win32" && process.env.STUDIO_LIVE_RUNTIME === "1")(
  "opens a visible application window from the development CLI even in a Node-mode terminal",
  async () => {
    const base = resolve("../.dev/studio-client/tmp/cli-live");
    await mkdir(base, { recursive: true });
    const profile = await mkdtemp(join(base, "profile-"));
    const [, ...args] = manifest.scripts["desktop:dev"].split(" ");
    const launcher = spawn(process.execPath, args, {
      cwd: process.cwd(),
      stdio: ["ignore", "pipe", "pipe", "ipc"],
      env: {
        ...process.env,
        ELECTRON_RUN_AS_NODE: "1",
        STUDIO_PROFILE_DIR: profile,
        ZEEK_USER_HOME: join(profile, "home"),
      },
    });
    const exited = once(launcher, "exit");
    let output = "";
    launcher.stdout?.on("data", (chunk) => { output += chunk; });
    launcher.stderr?.on("data", (chunk) => { output += chunk; });
    try {
      const deadline = Date.now() + 45000;
      let pid: number | undefined;
      while (!pid && Date.now() < deadline && launcher.exitCode === null) {
        const log = await readFile(join(profile, "logs/studio-dev.log"), "utf8").catch(() => "");
        const ready = log.split("\n").find((line) => line.includes('"event":"window_ready"'));
        if (ready) pid = JSON.parse(ready).pid;
        else await sleep(150);
      }
      expect(pid, output).toBeTypeOf("number");
      const handle = await execute("powershell.exe", [
        "-NoProfile", "-Command", `(Get-Process -Id ${pid}).MainWindowHandle`,
      ], { windowsHide: true });
      expect(Number(handle.stdout.trim()), "The Electron window must be visible on the desktop.").toBeGreaterThan(0);
    } finally {
      if (launcher.connected) launcher.disconnect();
      if (launcher.exitCode === null && launcher.signalCode === null) {
        const stopped = await Promise.race([exited.then(() => true), sleep(10000, false, { ref: false })]);
        if (!stopped && launcher.pid) {
          await execute("taskkill.exe", ["/PID", String(launcher.pid), "/T", "/F"], { windowsHide: true });
        }
      }
      await exited;
      await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
    }
  },
  75000,
);
