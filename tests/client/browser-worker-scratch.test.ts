import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { expect, test } from "vitest";
import { BrowserWorkerScratch } from "../../apps/desktop/browser/worker-scratch";

test("retiring a worker preserves a directory replaced after allocation", async () => {
  const owner = resolve(".dev/studio-client/tmp/browser-worker-scratch");
  await mkdir(owner, { recursive: true });
  const root = await mkdtemp(join(owner, "run-"));
  try {
    const allocation = await new BrowserWorkerScratch(root).create();
    const original = dirname(allocation.profile);
    await rename(original, join(root, "moved"));
    await mkdir(original);
    const note = join(original, "keep.txt");
    await writeFile(note, "Belongs to the replacement.");
    await allocation.dispose();
    expect(await readFile(note, "utf8")).toBe("Belongs to the replacement.");
  } finally {
    if (dirname(root) !== owner) throw new Error("Unexpected test directory.");
    await rm(root, { recursive: true, force: true });
  }
});
