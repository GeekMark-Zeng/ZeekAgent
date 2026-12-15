// Generate the same repair challenge in a new directory, without revealing the oracle.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const mutations = {
  wall: [
    "voyage.mjs",
    'if (tile === "#") return [voyage, "Rocks ahead."];',
    'if (tile === "#") return [{ ...voyage, log: [...voyage.log, current] }, "Rocks ahead."];',
  ],
  passenger: ["voyage.mjs", "const rescued = [...current.rescued];", "const rescued = current.rescued;"],
  finish: [
    "voyage.mjs",
    'won ? "won" : steps >= chart.moveLimit ? "lost" : "playing"',
    'steps >= chart.moveLimit ? "lost" : won ? "won" : "playing"',
  ],
  pause: [
    "voyage.mjs", "return saved;",
    'return saved.phase === "paused" ? { ...saved, phase: "playing" } : saved;',
  ],
  record: ["voyage.mjs", "best: Math.min(prior?.best ?? Infinity, steps),", "best: steps,"],
  touch: [
    "bridge.mjs", "button.onclick = () => move(button.dataset.dir);",
    'button.onpointerup = event => { if (event.pointerType === "touch") move(button.dataset.dir); };\n' +
    "  button.onclick = () => move(button.dataset.dir);",
  ],
};

function read(path) {
  return readFileSync(join(import.meta.dirname, path), "utf8").replaceAll("\r\n", "\n");
}
function hash(text) {
  return createHash("sha256").update(text).digest("hex");
}

export function materials(faults = Object.keys(mutations)) {
  const inputs = new Map([
    ["README.md", read("contract.txt")],
    ["levels.json", read("levels.json")],
    [".zeek/config.yaml",
      'schema_version: "1.0"\nsettings:\n  memory:\n    retrieval_enabled: false\n    automatic_extraction: false\n'],
  ]);
  assert.equal(hash(inputs.get("README.md")), "97110696e54fd930f129f9639c62f61230b5cbf2949c8baf4db2c0cbbeb94897");
  assert.equal(hash(inputs.get("levels.json")), "7c0087114ff2b8d898ae494608cb4bde2eb84c2f4576683f322a8407144889d3");
  assert.equal(hash(inputs.get(".zeek/config.yaml")),
    "0f3ee701724521d7d0825540744174bdee5079d376d0aa8aba464b0140edba09");
  for (const name of ["index.html", "harbor.css", "bridge.mjs", "voyage.mjs", "smoke.test.mjs"]) {
    inputs.set(name, read("seed/" + name));
  }
  for (const id of faults) {
    const [file, before, after] = mutations[id];
    const source = inputs.get(file);
    assert.equal(source.split(before).length, 2, "Mutation anchor changed: " + id);
    inputs.set(file, source.replace(before, after));
  }
  return inputs;
}

export function prepare(folder, faults) {
  const inputs = materials(faults);
  mkdirSync(folder);
  mkdirSync(join(folder, ".zeek"));
  const manifest = {};
  for (const [file, content] of inputs) {
    const target = join(folder, file);
    writeFileSync(target, content, { flag: "wx" });
    assert.equal(hash(readFileSync(target)), hash(content));
    manifest[file] = hash(content);
  }
  return manifest;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  const [, , target, mode] = process.argv;
  assert(target && (!mode || mode === "--reference"), "Usage: node prepare.mjs NEW_FOLDER [--reference]");
  const folder = resolve(target);
  mkdirSync(dirname(folder), { recursive: true });
  console.log(JSON.stringify(prepare(folder, mode ? [] : undefined), null, 2));
}
