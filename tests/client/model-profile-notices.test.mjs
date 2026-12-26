import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { writeNativeNotices } from "../../tooling/packaging/native-runtime.mjs";

test("the release notice includes both profile sources and their original license", (t) => {
  const root = fileURLToPath(new URL("../../", import.meta.url));
  const directory = join(root, "resources/providers/model-profiles");
  const stage = mkdtempSync(join(tmpdir(), "zeek-profile-license-"));
  t.after(() => rmSync(stage, { recursive: true, force: true }));
  writeFileSync(join(stage, "LICENSE"), "Synthetic dependency notice");
  writeNativeNotices(root, stage, {
    packages: [
      { id: "local", name: "zeekagent-server" },
      {
        id: "dependency",
        name: "test-library",
        source: "synthetic",
        version: "1.0.0",
        manifest_path: join(stage, "Cargo.toml"),
      },
    ],
    resolve: {
      nodes: [
        { id: "local", deps: [{ pkg: "dependency", dep_kinds: [{ kind: null }] }] },
        { id: "dependency", deps: [] },
      ],
    },
  });
  const text = readFileSync(join(stage, "RUST-NOTICES.txt"), "utf8");
  assert.ok(text.includes("Synthetic dependency notice"));
  for (const name of ["langchain-openai", "langchain-anthropic"]) {
    const entry = JSON.parse(readFileSync(join(directory, name + ".json"), "utf8"));
    assert.ok(text.includes(name + " " + entry.version));
  }
  assert.ok(text.includes(readFileSync(join(directory, "LICENSE"), "utf8")));
});
