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

export async function measureDesktopLayout(
  name: "draft-reading" | "workflow-viewport" | "resource-drawer" | "dock-menu" | "diff-review" | "resource-form"
    | "session-directory" | "tab-motion" | "status-motion",
) {
  const temporary = resolve(".dev/studio-client/tmp", name);
  await mkdir(temporary, { recursive: true });
  const root = await mkdtemp(join(temporary, "probe-"));
  if (!root.startsWith(temporary + sep))
    throw new Error("Unexpected test location");
  try {
    await mkdir(join(root, "profile"));
    await build({
      entryPoints: [join(import.meta.dirname, `${name}.tsx`)],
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
    await copyFile("tests/client/helpers/desktop-layout-window.cjs", entry);
    await copyFile(join(import.meta.dirname, `${name}-window.cjs`), join(root, "measure.cjs"));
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
    return JSON.parse(await readFile(join(root, "result.json"), "utf8"));
  } finally {
    await rm(root, { force: true, recursive: true });
  }
}
