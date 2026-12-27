// Only files matching the original manifests may count as a historical replay.
// Browser workers receive the smaller read-only set in each scenario.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  closeSync,
  fstatSync,
  lstatSync,
  mkdirSync,
  openSync,
  readFileSync,
  realpathSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";
import { materials } from "../../evaluation/tide/prepare.mjs";
import { board, journey, proposal, views } from "./journeys.mjs";

const fixtures = resolve(import.meta.dirname, "../../evaluation/tide/fixtures");
const read = (name) => JSON.parse(readFileSync(join(fixtures, name)));
const { tide, lumen } = JSON.parse(readFileSync(join(import.meta.dirname, "seals.json")));
const digest = (content) => createHash("sha256").update(content).digest("hex");

export function seals() {
  const contract = read("criteria.json"),
    { runs } = read("observations.json");
  return Object.entries(tide).map(([sample, { folder, digest: seal }]) => {
    const entries = runs.filter((row) => row.sample === sample);
    assert.equal(entries.length, 1);
    const [row] = entries;
    assert.equal(row.pair, "P4");
    assert.equal(row.run, contract[sample].source_run_prefix);
    const files = Object.fromEntries(
      Object.keys(row.files)
        .sort()
        .map((name) => {
          assert.match(row.files[name], /^sha256:[0-9a-f]{64}$/);
          return [name, row.files[name].slice(7)];
        }),
    );
    assert.equal(row.frozen_manifest_sha256, seal);
    assert.equal(digest(JSON.stringify(files)), seal);
    const criteria = contract[sample].original;
    assert.equal(new Set(criteria.map((c) => c.id)).size, 4);
    for (const { viewport } of views) {
      const outcomes = criteria.filter((c) => c.viewport === viewport);
      assert.deepEqual(
        outcomes.map((c) => c.persistent),
        [true, false],
      );
    }
    return { sample, folder, files, criteria };
  });
}

export function checkedDirectory(directory) {
  const info = lstatSync(directory);
  assert.ok(
    info.isDirectory() && !info.isSymbolicLink() && realpathSync(directory) === directory,
    "Refusing a linked replay directory.",
  );
  return directory;
}

function local(root, name) {
  const parts = name.split("/");
  assert.ok(
    parts.every((part) => part === ".zeek" || /^[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*$/.test(part)),
    "Unexpected archive path",
  );
  let path = checkedDirectory(root);
  for (const part of parts.slice(0, -1)) path = checkedDirectory(join(path, part));
  return join(path, parts.at(-1));
}

export function inputsFromArchive(archive, relative, manifest) {
  const source = local(archive, relative);
  assert.ok(lstatSync(source, { throwIfNoEntry: false }), "Missing sealed project " + relative);
  checkedDirectory(source);
  const result = new Map();
  for (const [name, expected] of Object.entries(manifest)) {
    const path = local(source, name);
    const stat = lstatSync(path, { bigint: true });
    assert.ok(
      stat.isFile() && !stat.isSymbolicLink() && stat.nlink === 1n && realpathSync(path) === path,
      "Unsupported file or link in the archive",
    );
    assert.ok(stat.size <= 64n * 1024n * 1024n, "Oversized archive input");
    const file = openSync(path, "r");
    try {
      const opened = fstatSync(file, { bigint: true });
      assert.ok(
        opened.isFile() &&
          opened.nlink === 1n &&
          opened.dev === stat.dev &&
          opened.ino === stat.ino &&
          opened.size === stat.size,
        "File changed during archive inspection",
      );
      const bytes = readFileSync(file);
      assert.equal(digest(bytes), expected, "Mismatched sealed digest for " + name);
      if (/\.(?:html|m?js|css|json)$/.test(name) && !name.endsWith(".test.mjs")) result.set(name, bytes);
    } finally {
      closeSync(file);
    }
  }
  return result;
}

function referenceTide(faults = []) {
  const allowed = new Set(["index.html", "harbor.css", "bridge.mjs", "voyage.mjs", "levels.json"]);
  return new Map([...materials(faults)].filter(([name]) => allowed.has(name)));
}

function tideInput(archive, sample) {
  checkedDirectory(archive);
  const direct = lstatSync(join(archive, sample.sample), { throwIfNoEntry: false });
  if (!direct && !lstatSync(join(archive, "tide-repair-1216"), { throwIfNoEntry: false })) {
    throw new Error("Missing sealed project " + sample.sample);
  }
  const folder = direct ? sample.sample : "tide-repair-1216/" + sample.folder + "/project";
  return inputsFromArchive(archive, folder, sample.files);
}

function boardInput(archive, reference) {
  if (!reference) return inputsFromArchive(archive, "LumenBoard-1204", lumen);
  return new Map([["index.html", readFileSync(join(import.meta.dirname, "lumen-reference.html"))]]);
}

function scenario(folder, contents, calls, entry_mode) {
  const target = join(folder, "input");
  mkdirSync(folder);
  mkdirSync(target);
  const inputs = {};
  for (const name of [...contents.keys()].sort()) {
    const file = local(target, name);
    assert.equal(dirname(file), target);
    writeFileSync(file, contents.get(name), { flag: "wx" });
    inputs[name] = digest(contents.get(name));
  }
  assert.ok(Object.hasOwn(inputs, "index.html"));
  return {
    inputs,
    request: { engine: "chromium", entry_mode, entry_path: "index.html", input_paths: Object.keys(inputs), calls },
  };
}

export function produce(root, { project, archive, reference = false }) {
  checkedDirectory(root);
  assert.ok(reference ? !archive : !!archive, "Supply a sealed archive root or explicitly choose reference mode");
  const cases = [],
    proposals = [];
  const add = (contents, calls, mode) => {
    const item = scenario(join(root, "sample-" + cases.length), contents, calls, mode);
    cases.push(item.request);
    return item.inputs;
  };
  const identity = (name) => (reference ? "reference-" + name : name);
  if (project === "tide") {
    for (const sample of seals()) {
      const contents = reference ? referenceTide() : tideInput(archive, sample);
      for (const view of views) {
        const path = journey(view);
        const inputs = add(contents, path.calls, "http");
        const criteria = sample.criteria.filter((c) => c.viewport === view.viewport);
        proposals.push({
          sample: identity(sample.sample),
          ...view,
          inputs,
          criteria,
          pairs: path.pairs,
          report: proposal(criteria, Object.keys(inputs), path),
        });
      }
    }
  } else if (project === "lumen") {
    const contents = boardInput(archive, reference);
    for (const view of views) {
      const { calls, steps } = board(view);
      const inputs = add(contents, calls, "file");
      proposals.push({ sample: identity("lumen"), ...view, inputs, steps });
    }
  } else {
    assert.ok(reference && project === "controls", "Unexpected project");
    const path = journey(views[1]);
    for (const faults of [[], ["touch"], ["pause"]]) {
      const inputs = add(referenceTide(faults), path.calls.slice(0, path.pairs[1][1] + 1), "http");
      proposals.push({ sample: "control-" + (faults[0] ?? "clean"), inputs });
    }
  }
  writeFileSync(join(root, "scenarios.json"), JSON.stringify(cases), { flag: "wx" });
  writeFileSync(join(root, "proposals.json"), JSON.stringify(proposals), { flag: "wx" });
  return {
    project,
    source: reference ? "reference" : "sealed",
    scenarios: cases.length,
    contracts: proposals.map((m) => m.sample),
    inputs: proposals.map((m) => m.inputs),
  };
}

export function unchanged(root, batch) {
  checkedDirectory(root);
  for (const [i, files] of batch.inputs.entries()) {
    const sample = checkedDirectory(join(root, "sample-" + i));
    inputsFromArchive(sample, "input", files);
  }
}
