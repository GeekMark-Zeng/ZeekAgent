// Bound read access to explicitly named documents and controlled fixture directories.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { closeSync, fstatSync, lstatSync, openSync, readFileSync, realpathSync } from "node:fs";
import { join } from "node:path";

export const digest = (content) => createHash("sha256").update(content).digest("hex");

// The earlier signed manifests used ASCII file names and a spaced, sorted map.
export function manifest(entries) {
  const fields = Object.keys(entries)
    .sort()
    .map((key) => JSON.stringify(key) + ": " + JSON.stringify(entries[key]));
  return "{" + fields.join(", ") + "}";
}

export function checkedDirectory(directory) {
  const info = lstatSync(directory);
  assert.ok(
    info.isDirectory() && !info.isSymbolicLink() && realpathSync(directory) === directory,
    "Refusing a linked replay directory.",
  );
  return directory;
}

export function local(root, name) {
  const parts = name.split("/");
  assert.ok(
    parts.every((part) => part === ".zeek" || /^[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*$/.test(part)),
    "Unexpected archive path",
  );
  let path = checkedDirectory(root);
  for (const part of parts.slice(0, -1)) path = checkedDirectory(join(path, part));
  return join(path, parts.at(-1));
}

export function readRegular(source, name, limit) {
  const path = local(source, name);
  const stat = lstatSync(path, { bigint: true });
  assert.ok(
    stat.isFile() && !stat.isSymbolicLink() && stat.nlink === 1n && realpathSync(path) === path,
    "Unsupported file or link in the archive",
  );
  assert.ok(stat.size <= BigInt(limit), "Oversized archive input");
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
    assert.equal(BigInt(bytes.length), opened.size, "A sealed file changed while loading.");
    return bytes;
  } finally {
    closeSync(file);
  }
}
