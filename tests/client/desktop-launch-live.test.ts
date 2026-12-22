import { spawn, execFile } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";
import { expect, it } from "vitest";
import manifest from "../../package.json";

const execute = promisify(execFile);

it.runIf(process.platform === "win32" && process.env.STUDIO_LIVE_RUNTIME === "1").each([
  ["development", []],
  ["debug", ["--debug"]],
] as const)(
  "opens a visible %s window in a Node-mode terminal and reports the owned native server PID",
  async (_mode, flags) => {
    const base = resolve(".dev/studio-client/tmp/cli-live");
    await mkdir(base, { recursive: true });
    const profile = await mkdtemp(join(base, "profile-"));
    const [, ...args] = manifest.scripts["desktop:dev"].split(" ");
    const launcher = spawn(process.execPath, [...args, ...flags], {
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
      let servicePid: number | undefined;
      while ((!pid || !servicePid) && Date.now() < deadline && launcher.exitCode === null) {
        const log = await readFile(join(profile, "logs/studio-dev.log"), "utf8").catch(() => "");
        const ready = log.split("\n").find((line) => line.includes('"event":"window_ready"'));
        const service = log.split("\n").find((line) => line.includes('"event":"service_ready"'));
        if (service) servicePid = JSON.parse(service).fields.service_pid;
        if (ready) pid = JSON.parse(ready).pid;
        if (!pid || !servicePid) await sleep(150);
      }
      expect(pid, output).toBeTypeOf("number");
      expect(servicePid, output).toBeTypeOf("number");
      if (!Number.isSafeInteger(servicePid) || !Number.isSafeInteger(pid)) throw new Error("Missing Studio process");
      const serviceName = await execute("powershell.exe", [
        "-NoProfile", "-Command", `(Get-Process -Id ${servicePid}).ProcessName`,
      ], { windowsHide: true });
      expect(serviceName.stdout.trim()).toBe("zeekagent-server");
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
