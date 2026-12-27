import { closeSync, fstatSync, lstatSync, openSync, readSync } from "node:fs";
import { assess } from "../scoring/replay.mjs";

// Snapshot one bounded append-only journal. The current writer may still be finishing its last line.
export function assessFile(path) {
  if (!path || path.startsWith("\\\\") || path.startsWith("//") || !lstatSync(path).isFile()) throw new Error();
  const fd = openSync(path, "r");
  try {
    const stat = fstatSync(fd);
    if (!stat.isFile() || stat.size > 64 * 1024 * 1024) throw new Error();
    const bytes = Buffer.alloc(stat.size);
    let offset = 0;
    while (offset < bytes.length) {
      const count = readSync(fd, bytes, offset, bytes.length - offset, offset);
      if (!count) throw new Error();
      offset += count;
    }
    const end = bytes.lastIndexOf(10);
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, end + 1));
    const rows = text
      .split(/\r?\n/)
      .filter(Boolean)
      .map((line) => {
        const row = JSON.parse(line);
        if (typeof row?.event !== "string") throw new Error();
        return row;
      });
    return assess(rows);
  } finally {
    closeSync(fd);
  }
}

if (import.meta.main) {
  try {
    if (process.argv.length !== 3) throw new Error();
    const result = assessFile(process.argv[2]);
    console.log(JSON.stringify(result, null, 2));
    process.exitCode = result.status === "passed" ? 0 : result.status === "growing" ? 1 : 2;
  } catch {
    console.error("Cannot read the selected replay. Use node evals/runners/assess.mjs JOURNAL.jsonl.");
    process.exitCode = 2;
  }
}
