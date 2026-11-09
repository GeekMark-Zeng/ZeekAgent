import { spawn, type ChildProcess } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { resolve, join, sep } from "node:path";
import { build } from "esbuild";
import { it, expect } from "vitest";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "handles real page dialogs without native windows and cancels pending dialogs on detach",
  async () => {
    const owner = resolve("../.dev/studio-client/tmp/browser-dialogs-live");
    await mkdir(owner, { recursive: true });
    const root = await mkdtemp(join(owner, "run-"));
    if (!root.startsWith(owner + sep))
      throw new Error("Test root escaped its owner.");
    let child: ChildProcess | undefined;
    try {
      const app = join(root, "app.cjs");
      await build({
        entryPoints: [resolve("tests/helpers/browser-dialogs-app.ts")],
        bundle: true,
        platform: "node",
        format: "cjs",
        external: ["electron"],
        outfile: app,
      });
      const env = { ...process.env };
      delete env.ELECTRON_RUN_AS_NODE;
      child = spawn(
        resolve("node_modules/electron/dist/electron.exe"),
        [app, root, resolve("../CoreService/src/builtin/browser_sdk")],
        { windowsHide: true, env, stdio: ["ignore", "ignore", "pipe"] },
      );
      let errors = "";
      child.stderr?.on("data", (chunk) => {
        errors = (errors + chunk).slice(-6000);
      });
      const timeout = setTimeout(() => child?.kill(), 25000);
      const [code] = await once(child, "exit");
      clearTimeout(timeout);
      const failure = await readFile(join(root, "error.txt"), "utf8").catch(
        () => "",
      );
      expect(code, failure || errors).toBe(0);
      const result = JSON.parse(
        await readFile(join(root, "result.json"), "utf8"),
      );
      expect(result.confirmAccept).toBe(true);
      expect(result.confirmCancel).toBe(false);
      expect(result.nativeDialogs).toBe(0);
      expect(result.pendingCancelled).toBe(false);
      expect(result.defaultRestored).toBe(true);
      expect(
        result.scenario.map((step: { status: string }) => step.status),
      ).toEqual(Array(7).fill("success"));
      expect(result.unexpected.at(-1)).toMatchObject({ status: "error" });
      expect(result.unexpected.at(-1).text).toContain("Unexpected page dialog");
      expect(result.unconsumed.at(-1)).toMatchObject({ status: "error" });
      expect(result.unconsumed.at(-1).text).toContain("not observed");
      expect(result.mismatch.at(-1)).toMatchObject({ status: "error" });
      expect(result.mismatch.at(-1).text).toContain("did not match");
      expect(result.fileChooserKeptWindowEnabled).toBe(true);
      expect(result.fileChooserListenersRestored).toBe(true);
      expect(
        result.fileSelection.map((step: { status: string }) => step.status),
        JSON.stringify(result.fileSelection.at(-1)),
      ).toEqual(Array(4).fill("success"));
      for (const resultName of [
        "orphanUpload",
        "mismatchedUpload",
        "scriptedUpload",
      ]) {
        expect(result[resultName].at(-1).status, resultName).toBe("error");
        expect(result[resultName].at(-1).text).toContain(
          "visible upload control",
        );
      }
      expect(
        result.visibleUpload.map((step: { status: string }) => step.status),
      ).toEqual(["success", "success"]);
    } finally {
      child?.kill();
      await rm(root, { recursive: true, force: true });
    }
  },
  35000,
);
