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

// The development shell is not the runtime distributed to isolated WebKit jobs.
const version = "v26.15.0";
// https://nodejs.org/dist/v26.15.0/SHASUMS256.txt (win-x64/node.exe)
const expected = "833569f1bb586ea2e7547383f02b5f1fc3fb70fd9204399c40625603c3794588";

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
  await prepareNodeLicense(binary, destination, cache, { version, fetcher });
  cpSync(binary, join(destination, "node.exe"));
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
