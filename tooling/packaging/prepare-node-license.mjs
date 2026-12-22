import { createHash, randomUUID } from "node:crypto";
import {
  cpSync,
  createReadStream,
  createWriteStream,
  existsSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, join } from "node:path";
import { pipeline } from "node:stream/promises";

// The service compiles this same win-x64 node.exe pin into its executable.
const { version, sha256: expected, license_sha256: expectedNotice } = JSON.parse(
  readFileSync(new URL("../../resources/browser_sdk/node-runtime.json", import.meta.url), "utf8"),
);
if (
  !/^v\d+\.\d+\.\d+$/.test(version) ||
  ![expected, expectedNotice].every((value) => /^[0-9a-f]{64}$/.test(value))
) {
  throw new Error("Invalid Node distribution lock.");
}

async function verified(path) {
  if (!existsSync(path)) return false;
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  return hash.digest("hex") === expected;
}

export async function preparePinnedNode(destination, cache, fetcher = fetch) {
  const binary = join(cache, `node-${version}.exe`);
  if (!(await verified(binary))) {
    const temp = `${binary}.${randomUUID()}.part`;
    try {
      const response = await fetcher(`https://nodejs.org/dist/${version}/win-x64/node.exe`);
      if (!response.ok || !response.body) throw new Error("Pinned Node download failed.");
      await pipeline(response.body, createWriteStream(temp, { flags: "wx" }));
      if (!(await verified(temp))) throw new Error("Unexpected Node runtime digest.");
      renameSync(temp, binary);
    } finally {
      rmSync(temp, { force: true });
    }
  }
  await prepareNodeLicense(binary, destination, cache, { version, fetcher, expectedNotice });
  cpSync(binary, join(destination, "node.exe"));
}

export async function prepareNodeLicense(
  executable,
  destination,
  cache,
  { version = process.version, fetcher = fetch, expectedNotice } = {},
) {
  if (!/^v\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$/.test(version))
    throw new Error("Invalid Node version for its license notice.");
  // A shared cache may contain another component's generic LICENSE.
  const license = !expectedNotice && ["LICENSE", "LICENSE.txt", "LICENSE.md"]
    .map((name) => join(dirname(executable), name))
    .find(existsSync);
  const notice = join(destination, "NODE-LICENSE.txt");
  if (license) cpSync(license, notice);
  else {
    const cached = join(cache, `node-${version}-LICENSE.txt`);
    const valid = (content) =>
      content.startsWith("Node.js is licensed") &&
      Buffer.byteLength(content) <= 512 * 1024 &&
      (!expectedNotice || createHash("sha256").update(content).digest("hex") === expectedNotice);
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
