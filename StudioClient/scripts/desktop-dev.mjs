import { spawn } from "node:child_process";
import { once } from "node:events";
import { resolve } from "node:path";
import electron from "electron";
const root = resolve(import.meta.dirname, "..");
async function run(file, args) {
  const child = spawn(file, args, {
    cwd: root,
    stdio: "inherit",
    windowsHide: true,
  });
  const [code] = await once(child, "exit");
  if (code !== 0) throw new Error(`Desktop preparation failed (${code}).`);
}
await run(process.execPath, ["scripts/prepare-sidecar.mjs"]);
await run(process.execPath, ["scripts/build-desktop.mjs"]);
const { createServer } = await import("vite");
const server = await createServer({ root });
await server.listen();
const child = spawn(electron, [root], {
  cwd: root,
  stdio: "inherit",
  windowsHide: true,
  env: { ...process.env, STUDIO_DEV_SERVER: "1" },
});
const close = async () => {
  if (child.exitCode === null) child.kill();
  await server.close();
};
process.once("SIGINT", () => void close());
process.once("SIGTERM", () => void close());
child.once("exit", async (code) => {
  await server.close();
  process.exitCode = code ?? 1;
});
