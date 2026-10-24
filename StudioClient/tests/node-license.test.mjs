import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { prepareNodeLicense } from "../scripts/prepare-node-license.mjs";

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
