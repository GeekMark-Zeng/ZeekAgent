import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { prepareNodeLicense, preparePinnedNode } from "../../tooling/packaging/prepare-node-license.mjs";

test("a stale Node cache and an unverified download cannot replace the packaged runtime", async (t) => {
  const root = mkdtempSync(join(tmpdir(), "zeek-node-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const output = join(root, "output");
  mkdirSync(output);
  writeFileSync(join(root, "node-v26.15.0.exe"), "truncated cache");
  writeFileSync(join(output, "node.exe"), "prior runtime");
  const downloads = [];
  await assert.rejects(
    preparePinnedNode(output, root, async (url) => {
      downloads.push(url);
      return new Response("corrupt binary");
    }),
    /digest/,
  );
  assert.deepEqual(downloads, ["https://nodejs.org/dist/v26.15.0/win-x64/node.exe"]);
  assert.equal(readFileSync(join(output, "node.exe"), "utf8"), "prior runtime");
});

test("a matching cached Node notice permits an offline rebuild", async (t) => {
  const root = mkdtempSync(join(tmpdir(), "zeek-license-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const [bin, output, cache] = ["bin", "output", "cache"].map((name) =>
    join(root, name),
  );
  for (const path of [bin, output, cache]) mkdirSync(path);
  const notice = "Node.js is licensed under the MIT license.\n";
  let downloads = 0;
  const options = {
    version: "v26.5.1",
    fetcher: async () => {
      downloads++;
      assert.equal(
        downloads,
        1,
        "A verified version notice must be reusable offline",
      );
      return new Response(notice);
    },
  };
  await prepareNodeLicense(join(bin, "node.exe"), output, cache, options);
  rmSync(join(output, "NODE-LICENSE.txt"));
  await prepareNodeLicense(join(bin, "node.exe"), output, cache, options);
  assert.equal(downloads, 1);
  assert.equal(readFileSync(join(output, "NODE-LICENSE.txt"), "utf8"), notice);
  await assert.rejects(
    prepareNodeLicense(join(bin, "node.exe"), output, cache, {
      version: "v26.5.2",
      fetcher: async () => {
        throw new Error("offline");
      },
    }),
    /offline/,
  );
});

test("a generic neighboring notice cannot stand in for a pinned Node license", async (t) => {
  const root = mkdtempSync(join(tmpdir(), "zeek-notice-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const output = join(root, "output");
  mkdirSync(output);
  writeFileSync(join(root, "LICENSE"), "Unrelated component");
  writeFileSync(join(output, "NODE-LICENSE.txt"), "previous");
  await assert.rejects(
    prepareNodeLicense(join(root, "node.exe"), output, root, {
      version: "v26.15.0",
      expectedNotice: "a".repeat(64),
      fetcher: async () => new Response("Node.js is licensed under the MIT license.\n"),
    }),
    /license/i,
  );
  assert.equal(readFileSync(join(output, "NODE-LICENSE.txt"), "utf8"), "previous");
});
