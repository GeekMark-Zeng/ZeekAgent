import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { requireBundledFile } from "../runtime/bundled";
import type { ServicePaths } from "../service/paths";

declare const STUDIO_MAINTENANCE_DIGEST: string;

// The renderer may select a language, never a file, profile, command or consent bit.
export async function prepareMaintenance(paths: ServicePaths, packaged: boolean, language: "en" | "zh-CN") {
  const directory = dirname(paths.runtime);
  const program = join(directory, "studio-maintenance.exe");
  const verify = async () => {
    await requireBundledFile(program);
    if (createHash("sha256").update(await readFile(program)).digest("hex") !== STUDIO_MAINTENANCE_DIGEST)
      throw new Error("Unexpected maintenance program.");
  };
  await verify();
  return async () => {
    await verify();
    // The npm launcher owns the Windows job lifetime. It must stay alive through
    // the review even after Electron and the profile's Chromium handles are gone.
    if (!packaged && process.connected && process.send) {
      const send = process.send.bind(process);
      await new Promise<void>((resolve, reject) => {
        send(`studio:maintenance:${language}`, error => error ? reject(error) : resolve());
      });
      return;
    }
    const child = spawn(program, [packaged ? "installed" : "development", language, String(process.pid)], {
      cwd: directory, detached: true, stdio: "ignore",
    });
    await once(child, "spawn");
    child.unref();
  };
}
