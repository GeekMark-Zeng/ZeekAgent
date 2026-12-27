// A batch may reconstruct only the exact request and the complete approved
// source set. A changed command, test, page or README invalidates the batch.
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { basename, isAbsolute, join, relative, resolve, sep } from "node:path";
import { repo } from "../../benchmarks/native-service.mjs";
import { checkedDirectory, digest, local, manifest, readRegular } from "./inputs.mjs";

const requestHash = "75f3939ba38826e1852dcea3f4d420bbf8f2b697c0e72bf0e01b153aa8f4bcec";
const projectHash = "eebd0458c26f490e9716da39980f3c8bfd60371fc101c68e4909292f11c9ccdc";

const suites = {
  AtlasPlanner: [
    "python",
    ["-m", "unittest", "-v", "test_planner"],
    5,
    "Multi-resource contention, deterministic selection and invalid graphs.",
  ],
  MosaicJournal: [
    "python",
    ["-m", "unittest", "-v", "test_journal", "test_acceptance"],
    8,
    "Atomicity, duplicate requests, reopened state and competing writers.",
  ],
  RillMetrics: [
    "python",
    ["-m", "unittest", "-v", "test_metrics", "test_input_types"],
    10,
    "Window closure, watermark movement and duplicate handling.",
  ],
  LumenBoard: [
    "node",
    ["--test", "tests/core.test.js"],
    4,
    "Core graph, desktop and narrow layout, dependencies, saved data and recovery.",
  ],
  QuillQuery: [
    "node",
    ["--test", "tests/query.test.mjs", "tests/readme-escapes.test.mjs"],
    10,
    "Offline queries, error handling and documented escape sequences.",
  ],
};

export function batched(request, loader) {
  assert.ok(
    [...request].length === 1162 && digest(JSON.stringify(request)) === requestHash,
    "The archived batch prompt is not the approved source.",
  );
  const [, ...rows] = request.split("\n\n");
  const ending = rows.pop();
  assert.equal(rows.length, 5);
  const duties = {},
    projects = {},
    listing = {};
  for (const line of rows) {
    const name = line.split(/[:\uff1a]/, 1)[0];
    assert.match(name, /^[A-Za-z]+-\d{4}$/);
    const [title] = name.split("-");
    assert.ok(Object.hasOwn(suites, title) && !Object.hasOwn(projects, name));
    const files = loader(name);
    const [program, argv, expected, summary] = suites[title];
    for (const [path, text] of Object.entries(files)) listing[name + "/" + path] = "sha256:" + digest(text);
    duties[name] = line;
    projects[name] = { name, title, files, program, argv, expected, summary, reference: false };
  }
  assert.deepEqual(new Set(Object.values(projects).map((p) => p.title)), new Set(Object.keys(suites)));
  assert.equal(Object.keys(listing).length, 24);
  assert.equal(digest(manifest(listing)), projectHash, "The batch contains unapproved project inputs.");
  return { request, duties, projects, ending, reference: false };
}

function project(root) {
  const items = new Map();
  const visit = (folder, prefix = "") => {
    checkedDirectory(folder);
    assert.ok(prefix.split("/").length <= 6, "Unexpected archive depth.");
    const entries = readdirSync(folder, { withFileTypes: true });
    assert.ok(entries.length > 0 && entries.length <= 24);
    for (const entry of entries) {
      const file = local(folder, entry.name);
      assert.equal(basename(file), entry.name);
      if (entry.isDirectory()) visit(file, prefix + entry.name + "/");
      else {
        const path = prefix + entry.name;
        assert.ok(items.size < 24 && !items.has(path) && entry.isFile());
        const bytes = readRegular(folder, entry.name, 65535);
        const text = bytes.toString("utf8");
        assert.ok(Buffer.from(text).equals(bytes), "Project inputs must be UTF-8.");
        items.set(path, text);
      }
    }
  };
  visit(root);
  return Object.fromEntries(items);
}

export function projectFiles(directory) {
  const base = resolve(repo, ".dev"),
    root = resolve(directory);
  const inside = relative(base, root);
  assert.ok(
    inside && inside !== ".." && !inside.startsWith(".." + sep) && !isAbsolute(inside),
    "Select a folder under .dev.",
  );
  checkedDirectory(base);
  checkedDirectory(root);
  const request = readRegular(root, "request.txt", 8192).toString("utf8");
  return batched(request, (name) => project(join(root, name)));
}
