import { spawn } from "node:child_process";
import { readFile, mkdtemp, rm } from "node:fs/promises";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";
import { build } from "esbuild";
import { expect, it } from "vitest";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("a normal desktop exit is not held open by its monitor", async () => {
  const directory = await mkdtemp(join(tmpdir(), "studio-monitor-"));
  const bundle = join(directory, "monitor.cjs");
  const log = join(directory, "exit.log");
  await build({ entryPoints: ["desktop/main/process-monitor.ts"], outfile: bundle, platform: "node", format: "cjs", bundle: true });
  const diagnostics = join(directory, "diagnostics.jsonl");
  const script = `const {startProcessMonitor}=require(${JSON.stringify(bundle)}); const monitor=startProcessMonitor(${JSON.stringify(resolve("desktop-resources/core-runtime"))},${JSON.stringify(log)},(event,fields)=>require('node:fs').appendFileSync(${JSON.stringify(diagnostics)},JSON.stringify({event,fields})+'\\n')); setTimeout(()=>monitor.shutdown(),500);`;
  const child = spawn(process.execPath, ["-e", script], { windowsHide: true, stdio: "ignore" });
  const exited = new Promise<number | null>(resolve => child.once("exit", resolve));
  const timer = new AbortController();
  const result = await Promise.race([exited, new Promise<string>(resolve => { const timeout = setTimeout(() => resolve("still-running"), 4000); timer.signal.addEventListener("abort", () => clearTimeout(timeout)); })]);
  timer.abort();
  try {
    expect(result).toBe(0);
    let evidence = "";
    for (let attempt = 0; attempt < 30; attempt++) {
      evidence = await readFile(log, "utf8").catch(() => "");
      if (evidence) break;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    expect(evidence, await readFile(diagnostics, "utf8").catch(() => "No monitor stderr")).not.toBe("");
    expect(JSON.parse(evidence)).toMatchObject({ pid: child.pid, exit_code: 0, shutdown_requested: true });
  } finally {
    if (child.exitCode === null) child.kill();
    await exited;
    await new Promise(resolve => setTimeout(resolve, 200));
    await rm(directory, { recursive: true, force: true });
  }
}, 12000);
