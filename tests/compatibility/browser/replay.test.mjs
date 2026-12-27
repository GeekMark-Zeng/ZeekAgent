import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { linkSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import test from "node:test";
import { inputsFromArchive, produce, seals } from "./fixtures.mjs";

function scratch(t) {
  const root = resolve(import.meta.dirname, "../../../.dev/studio-client/tmp");
  mkdirSync(root, { recursive: true });
  const base = realpathSync(root),
    path = mkdtempSync(join(base, "browser-contract-"));
  t.after(() => {
    assert.equal(dirname(path), base);
    assert.equal(path, realpathSync(path));
    rmSync(path, { recursive: true, maxRetries: 3 });
  });
  return path;
}

const digest = (content) => createHash("sha256").update(content).digest("hex");

test("both P4 manifests match their original runs and both viewport criteria", () => {
  const projects = seals();
  assert.deepEqual(
    projects.map((row) => row.sample),
    ["1679c7", "f9402c"],
  );
  for (const project of projects) {
    assert.equal(project.criteria.length, 4);
    for (const viewport of ["desktop", "narrow"]) {
      assert.deepEqual(
        project.criteria.filter((row) => row.viewport === viewport).map((row) => row.persistent),
        [true, false],
      );
    }
  }
});

test("explicit archive mode never substitutes an available reference project", (t) => {
  const root = scratch(t),
    source = join(root, "archive"),
    target = join(root, "batch");
  mkdirSync(source);
  mkdirSync(target);
  assert.throws(() => produce(target, { project: "tide", archive: source }), /Missing sealed project/);
});

test("only the manifest's exact bytes may enter a sealed replay", (t) => {
  const root = scratch(t),
    source = join(root, "original");
  mkdirSync(source);
  writeFileSync(join(source, "index.html"), "unchanged");
  writeFileSync(join(source, "unrelated.txt"), "unrelated");
  const valid = inputsFromArchive(root, "original", { "index.html": digest("unchanged") });
  assert.deepEqual([...valid.keys()], ["index.html"]);
  assert.equal(valid.get("index.html").toString(), "unchanged");
  assert.throws(() => inputsFromArchive(root, "original", { "index.html": digest("replaced") }), /digest/i);
  assert.throws(() => inputsFromArchive(root, "original", { "../index.html": digest("unchanged") }), /path/i);
});

test("linked files cannot act as sealed browser inputs", (t) => {
  const root = scratch(t),
    source = join(root, "original");
  mkdirSync(source);
  const other = join(root, "other.html");
  writeFileSync(other, "content");
  linkSync(other, join(source, "index.html"));
  assert.throws(() => inputsFromArchive(root, "original", { "index.html": digest("content") }), /link/i);
});

test("reference Tide exercises both contracts without claiming either submitted program", (t) => {
  const root = scratch(t);
  const report = produce(root, { project: "tide", reference: true });
  assert.equal(report.source, "reference");
  const proposals = JSON.parse(readFileSync(join(root, "proposals.json")));
  const cases = JSON.parse(readFileSync(join(root, "scenarios.json")));
  assert.equal(cases.length, 4);
  assert.deepEqual(
    proposals.map((r) => r.viewport),
    ["desktop", "narrow", "desktop", "narrow"],
  );
  assert.deepEqual(
    proposals.map((r) => r.sample),
    ["reference-1679c7", "reference-1679c7", "reference-f9402c", "reference-f9402c"],
  );
  for (const [i, meta] of proposals.entries()) {
    const scenario = cases[i];
    assert.equal(scenario.entry_mode, "http");
    assert.equal(meta.pairs.length, 4);
    assert.equal(scenario.calls.filter((c) => c.tool === "browser_tap").length, 39);
    assert.equal(meta.report.acceptance_items.length, 2);
    assert.ok(!scenario.input_paths.some((name) => name.endsWith(".test.mjs") || name.includes(".zeek")));
    for (const [from, to] of meta.pairs) {
      assert.deepEqual(scenario.calls[from], scenario.calls[to]);
      assert.equal(scenario.calls[from + 1].tool, "browser_reload");
    }
  }
});

test("Lumen uses labels and accessible dependency names before and after reload", (t) => {
  const root = scratch(t);
  produce(root, { project: "lumen", reference: true });
  const cases = JSON.parse(readFileSync(join(root, "scenarios.json")));
  assert.equal(cases.length, 2);
  for (const { entry_mode, calls } of cases) {
    assert.equal(entry_mode, "file");
    const select = calls.filter((c) => c.tool === "browser_select_option");
    assert.deepEqual(
      select.map((c) => c.arguments.labels),
      [["Research"], ["Design"], ["Design"], ["Build"]],
    );
    assert.ok(select.every((c) => !("values" in c.arguments)));
    const lists = calls.filter((c) => c.tool === "browser_verify_list_visible");
    assert.equal(lists.length, 2);
    assert.deepEqual(lists[0], lists[1]);
    assert.deepEqual(lists[0].arguments.items, [
      "Remove Research to Design connection",
      "Remove Design to Build connection",
    ]);
  }
});
