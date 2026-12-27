import { createHash } from "node:crypto";
import { lstat, readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { isDeepStrictEqual } from "node:util";
import { cases } from "../suites/cases.mjs";

const sha256 = (source) => createHash("sha256").update(source).digest("hex");

export function expectedInventory(project) {
  return new Map(Object.entries(project.files).map(([name, contents]) => [name, sha256(contents)]));
}

export async function inventory(directory) {
  const result = new Map();
  let entries = 0,
    total = 0;
  async function visit(folder) {
    for (const name of await readdir(join(directory, folder))) {
      if (++entries > 500) throw new Error("Too many evaluation entries");
      const relative = folder + name;
      const path = join(directory, relative);
      const info = await lstat(path);
      if (info.isSymbolicLink()) throw new Error("Unexpected link");
      if (info.isDirectory()) {
        await visit(relative + "/");
      } else {
        if (!info.isFile() || info.nlink !== 1) throw new Error("Unexpected evaluation file");
        if (info.size > 1024 * 1024 || (total += info.size) > 8 * 1024 * 1024) {
          throw new Error("Evaluation file size limit exceeded");
        }
        const content = await readFile(path);
        if (content.length !== info.size) throw new Error("Changing evaluation file");
        result.set(relative, sha256(content));
      }
    }
  }
  const root = await lstat(directory);
  if (!root.isDirectory() || root.isSymbolicLink()) throw new Error("Expected a regular evaluation directory");
  await visit("");
  return result;
}

export async function grade(name, directory, runOracle) {
  const project = cases.get(name);
  const given = expectedInventory(project);
  const before = await inventory(directory);
  const changes = [...new Set([...given.keys(), ...before.keys()])]
    .filter((file) => given.get(file) !== before.get(file))
    .sort();
  const disallowed = changes.filter(
    (file) =>
      !project.editable.includes(file) &&
      !(name !== "greeting" && !given.has(file) && /^[^/]+\.test\.mjs$/.test(file)),
  );
  if (disallowed.length) return { passed: false, changes, disallowed, functional: "not_run" };
  const verdict = await runOracle(directory, name);
  const stable = isDeepStrictEqual(before, await inventory(directory));
  return {
    passed: verdict.passed === true && verdict.termination === "completed" && verdict.exit_code === 0 && stable,
    changes,
    disallowed,
    functional: verdict.termination,
    exit_code: verdict.exit_code,
    stable_during_grading: stable,
  };
}
