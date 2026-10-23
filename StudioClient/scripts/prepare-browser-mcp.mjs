import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";

// Prepare only at build time. Runtime tasks cannot install or replace this preset.
export async function prepareBrowserMcp(source, destination, cache) {
  [source, destination, cache] = [source, destination, cache].map((path) =>
    resolve(path),
  );
  const npm = join(
    dirname(process.execPath),
    "node_modules/npm/bin/npm-cli.js",
  );
  if (!existsSync(npm))
    throw new Error("The build requires a Node distribution with npm.");
  const digest = createHash("sha256")
    .update(readFileSync(join(source, "package-lock.json")))
    .digest("hex");
  mkdirSync(cache, { recursive: true });
  for (const name of [
    "package.json",
    "package-lock.json",
    "launch.cjs",
    "preview.cjs",
  ])
    cpSync(join(source, name), join(cache, name));
  const marker = join(cache, "node_modules/.zeek-browser-lock");
  const run = (args) => {
    const result = spawnSync(process.execPath, args, {
      cwd: cache,
      env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: "0" },
      windowsHide: true,
      stdio: "inherit",
    });
    if (result.error) throw result.error;
    if (result.status !== 0)
      throw new Error("Pinned browser MCP preparation failed.");
  };
  if (!existsSync(marker) || readFileSync(marker, "utf8") !== digest) {
    run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]);
    writeFileSync(marker, digest);
  }
  run([join(cache, "node_modules/playwright/cli.js"), "install", "webkit"]);
  cpSync(cache, destination, { recursive: true });
  cpSync(process.execPath, join(destination, "node.exe"));
  await prepareNodeLicense(process.execPath, destination, cache);
}

export async function prepareNodeLicense(
  executable,
  destination,
  cache,
  { version = process.version, fetcher = fetch } = {},
) {
  if (!/^v\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$/.test(version))
    throw new Error("Invalid Node version for its license notice.");
  const license = ["LICENSE", "LICENSE.txt", "LICENSE.md"]
    .map((name) => join(dirname(executable), name))
    .find(existsSync);
  const notice = join(destination, "NODE-LICENSE.txt");
  if (license) cpSync(license, notice);
  else {
    const cached = join(cache, `node-${version}-LICENSE.txt`);
    const valid = (content) =>
      content.startsWith("Node.js is licensed") &&
      Buffer.byteLength(content) <= 512 * 1024;
    if (existsSync(cached) && valid(readFileSync(cached, "utf8"))) {
      cpSync(cached, notice);
      return;
    }
    const response = await fetcher(
      `https://raw.githubusercontent.com/nodejs/node/${version}/LICENSE`,
      { signal: AbortSignal.timeout(15000) },
    );
    if (!response.ok)
      throw new Error("The matching Node license notice is unavailable.");
    const content = await response.text();
    if (!valid(content)) throw new Error("Unexpected Node license response.");
    writeFileSync(cached, content);
    writeFileSync(notice, content);
  }
}
