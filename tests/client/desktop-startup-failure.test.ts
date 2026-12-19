import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";
import { DiagnosticLog } from "../../apps/desktop/main/diagnostics";
import { reportStartupFailure } from "../../apps/desktop/main/startup-failure";

it("persists a sanitized startup cause before a blocking dialog or immediate exit", async () => {
  const root = await mkdtemp(join(tmpdir(), "studio-startup-"));
  const path = join(root, "desktop.log");
  const log = new DiagnosticLog(path);
  const observations: string[] = [];
  let presented: Promise<string> | undefined;
  try {
    await reportStartupFailure(new Error("Monitor unavailable; api_key=PRIVATE"), log,
      () => { observations.push("dialog"); presented = readFile(path, "utf8").catch(() => ""); },
      () => { observations.push("quit"); });
    const content = await presented;
    expect(content).toContain("desktop_start_failed");
    expect(content).toContain("Monitor unavailable");
    expect(content).not.toContain("PRIVATE");
    expect(observations).toEqual(["dialog", "quit"]);
  } finally { await log.flush(); await rm(root, { recursive: true, force: true }); }
});
