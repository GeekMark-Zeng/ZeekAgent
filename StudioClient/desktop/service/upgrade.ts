import { spawn } from "node:child_process";
import { open } from "node:fs/promises";
import { join } from "node:path";
import type { ServicePaths } from "./paths";

// Only the bundled CLI chooses supported revisions, locks the directory and
// replaces the verified copy. Never execute the command formatted for display.
export async function upgradeDatabase(paths: ServicePaths): Promise<void> {
  const log = await open(paths.logPath, "a");
  try {
    await new Promise<void>((resolve, reject) => {
      const child = spawn(
        join(paths.runtime, "python.exe"),
        ["-I", "-m", "zeekagent", "database", "--data-dir", paths.dataDir, "upgrade"],
        {
          cwd: paths.dataDir,
          windowsHide: true,
          stdio: ["ignore", "ignore", log.fd],
        },
      );
      child.once("error", reject);
      child.once("close", (code) => {
        if (code === 0) resolve();
        else reject(new Error("Offline database upgrade failed."));
      });
    });
  } finally {
    await log.close();
  }
}
