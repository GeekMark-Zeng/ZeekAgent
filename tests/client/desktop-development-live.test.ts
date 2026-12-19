import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { expect, it } from "vitest";
import { createServer, type ViteDevServer } from "vite";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "renders the development application with Fast Refresh under the desktop CSP",
  async () => {
    const temporary = resolve(".dev/studio-client/tmp/development-live");
    await mkdir(temporary, { recursive: true });
    const root = await mkdtemp(join(temporary, "probe-"));
    const observation = join(root, "observation.json");
    let server: ViteDevServer | undefined;
    let child: ReturnType<typeof spawn> | undefined;
    let timeout: ReturnType<typeof setTimeout> | undefined;
    try {
      const available = await fetch("http://localhost:1420/", {
        signal: AbortSignal.timeout(1500),
      }).catch(() => null);
      if (available) {
        expect(await available.text()).toContain(
          "<title>ZeekAgent Studio</title>",
        );
      } else {
        server = await createServer({ configFile: resolve("vite.config.ts") });
        await server.listen();
      }
      const entry = join(root, "probe.cjs");
      const main = resolve("dist-desktop/main.cjs");
      await writeFile(
        entry,
        `const { app } = require('electron');
const { writeFileSync } = require('node:fs');
const messages = [];
let finished = false;
function finish(result) {
  if (finished) return;
  finished = true;
  clearTimeout(watchdog);
  writeFileSync(${JSON.stringify(observation)}, JSON.stringify({ ...result, messages }));
  app.quit();
}
const watchdog = setTimeout(() => finish({ error: 'Development page did not become ready.' }), 30000);
app.on('web-contents-created', (_event, contents) => {
  contents.on('console-message', details => {
    if (details.level === 'error') messages.push(details.message);
  });
  contents.once('did-finish-load', async () => {
    try {
      for (let attempt = 0; attempt < 40; attempt++) {
        const heading = await contents.executeJavaScript(
          "document.querySelector('.welcome h1')?.textContent || ''");
        if (heading) {
          const renderer = app.getAppMetrics().find(metric => metric.pid === contents.getOSProcessId());
          const nodeAccess = await contents.executeJavaScript("typeof process + ':' + typeof require");
          finish({ heading, url: contents.getURL(), sandboxed: renderer?.sandboxed, nodeAccess });
          return;
        }
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      finish({ error: 'React did not render the welcome heading.', url: contents.getURL() });
    } catch (error) { finish({ error: String(error) }); }
  });
});
require(${JSON.stringify(main)});
`,
      );
      const environment: NodeJS.ProcessEnv = {
        ...process.env,
        STUDIO_DEV_SERVER: "1",
        STUDIO_PROFILE_DIR: join(root, "profile"),
        ZEEK_USER_HOME: join(root, "user-home"),
      };
      delete environment.ELECTRON_RUN_AS_NODE;
      child = spawn(
        resolve("node_modules/electron/dist/electron.exe"),
        [entry],
        {
          cwd: process.cwd(),
          windowsHide: true,
          stdio: ["ignore", "pipe", "pipe"],
          env: environment,
        },
      );
      let errors = "";
      child.stderr?.on("data", (chunk: Buffer) => {
        errors += chunk.toString();
      });
      child.stdout?.resume();
      const exited = once(child, "exit");
      timeout = setTimeout(() => child?.kill(), 40000);
      const [code] = await exited;
      expect(code, errors).toBe(0);
      const result = JSON.parse(await readFile(observation, "utf8"));
      const report = resolve(
        ".dev/studio-client/reports/development-startup",
      );
      await mkdir(report, { recursive: true });
      await writeFile(
        join(report, "renderer.json"),
        JSON.stringify(result, null, 2),
      );
      expect(result.error, JSON.stringify(result)).toBeUndefined();
      expect(result.heading).toBeTruthy();
      expect(result.url).toBe("http://localhost:1420/");
      expect(result.sandboxed).toBe(true);
      expect(result.nodeAccess).toBe("undefined:undefined");
      expect(
        result.messages.filter((message: string) =>
          /content security policy|can't detect preamble/i.test(message),
        ),
      ).toEqual([]);
    } finally {
      if (timeout) clearTimeout(timeout);
      if (child && child.exitCode === null && child.signalCode === null) {
        child.kill();
        await once(child, "exit");
      }
      await server?.close();
      if (dirname(root) !== temporary)
        throw new Error("Invalid test cleanup path.");
      await rm(root, {
        recursive: true,
        force: true,
        maxRetries: 5,
        retryDelay: 200,
      });
    }
  },
  60000,
);
