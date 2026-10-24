import { cpSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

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
