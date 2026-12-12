import { execFile } from "node:child_process";
import {
  copyFile,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  writeFile,
} from "node:fs/promises";
import { join, resolve, sep } from "node:path";
import { promisify } from "node:util";
import { build } from "esbuild";
import { expect, it } from "vitest";

// Only a browser with real scroll clamping can reproduce a scroll event from an intermediate layout.
it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "keeps the transcript at the latest reply or the reader's chosen message during multiline edits",
  async () => {
    const temporary = resolve("../.dev/studio-client/tmp/draft-reading");
    await mkdir(temporary, { recursive: true });
    const root = await mkdtemp(join(temporary, "probe-"));
    if (!root.startsWith(temporary + sep))
      throw new Error("Unexpected test location");
    try {
      await mkdir(join(root, "profile"));
      await build({
        entryPoints: ["tests/helpers/draft-reading.tsx"],
        bundle: true,
        define: { "process.env.NODE_ENV": '"production"' },
        outfile: join(root, "view.js"),
      });
      await writeFile(
        join(root, "view.html"),
        `<!doctype html>
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self' 'unsafe-inline'">
<link rel="stylesheet" href="view.css"><div id="root"></div><script src="view.js"></script>`,
      );
      const entry = join(root, "entry.cjs");
      await copyFile("tests/helpers/draft-reading-window.cjs", entry);
      const env = { ...process.env };
      delete env.ELECTRON_RUN_AS_NODE;
      await promisify(execFile)(
        resolve("node_modules/electron/dist/electron.exe"),
        [entry],
        {
          windowsHide: true,
          env,
          timeout: 20000,
        },
      );
      const result = JSON.parse(
        await readFile(join(root, "result.json"), "utf8"),
      );
      expect(result.initial.top).toBeGreaterThan(0);
      expect(result.initial.gap).toBeLessThanOrEqual(1);
      expect(result.grown.editor).toBeGreaterThan(result.initial.editor);
      expect(result.grown.overflow).toBe(true);
      expect(result.grown.gap).toBeLessThanOrEqual(1);
      expect(result.edited.gap).toBeLessThanOrEqual(1);
      expect(result.reading.gap).toBeGreaterThan(100);
      expect(result.continued.top).toBe(result.reading.top);
    } finally {
      await rm(root, { force: true, recursive: true });
    }
  },
  30000,
);
