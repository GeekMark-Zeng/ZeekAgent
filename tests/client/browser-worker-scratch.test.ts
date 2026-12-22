import { spawnSync } from "node:child_process";
import {
  mkdir,
  mkdtemp,
  readFile,
  readdir,
  rename,
  rm,
  stat,
  symlink,
  writeFile,
} from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { expect, test } from "vitest";
import { BrowserWorkerScratch } from "../../apps/desktop/browser/worker-scratch";

test("retiring a worker preserves a directory replaced after allocation", async () => {
  await isolated(async (root) => {
    const allocation = await new BrowserWorkerScratch(root).create();
    const original = dirname(allocation.profile);
    await rename(original, join(root, "moved"));
    await mkdir(original);
    const note = join(original, "keep.txt");
    await writeFile(note, "Belongs to the replacement.");
    await allocation.dispose();
    expect(await readFile(note, "utf8")).toBe("Belongs to the replacement.");
  });
});

async function isolated(check: (root: string) => Promise<void>) {
  const owner = resolve(".dev/studio-client/tmp/browser-worker-scratch");
  await mkdir(owner, { recursive: true });
  const root = await mkdtemp(join(owner, "leases-"));
  try {
    await check(root);
  } finally {
    if (dirname(root) !== owner) throw new Error("Unexpected test directory.");
    await rm(root, { recursive: true, force: true });
  }
}

test("closing a preview preserves another owner's replacement lease", async () => {
  await isolated(async (root) => {
    const allocation = await new BrowserWorkerScratch(root).create();
    const lease = dirname(allocation.profile) + ".lease";
    await writeFile(lease, "unrelated replacement");
    await allocation.dispose();
    expect(await readFile(lease, "utf8")).toBe("unrelated replacement");
    expect((await stat(allocation.profile)).isDirectory()).toBe(true);
  });
});

test("a directory junction cannot redirect preview allocations into protected storage", async () => {
  await isolated(async (root) => {
    const protectedRoot = join(root, "original");
    await mkdir(protectedRoot);
    const linked = join(root, "profiles");
    await symlink(protectedRoot, linked, "junction");
    await expect(
      new BrowserWorkerScratch(join(linked, "preview")).create(),
    ).rejects.toThrow();
    expect(await readdir(protectedRoot)).toEqual([]);
  });
});

async function staleLease(scratch: BrowserWorkerScratch) {
  const expired = await scratch.create();
  const ended = spawnSync(process.execPath, ["-e", "process.exit(0)"], {
    windowsHide: true,
  });
  expect(ended.status).toBe(0);
  const old = dirname(expired.profile);
  const stale = old.replace(
    "worker-" + process.pid + "-",
    "worker-" + ended.pid + "-",
  );
  await rename(old, stale);
  await rename(old + ".lease", stale + ".lease");
  return stale;
}

test("a closed pairing leaves recovery to the next owner", async () => {
  await isolated(async (root) => {
    const scratch = new BrowserWorkerScratch(root);
    const stale = await staleLease(scratch);
    await scratch.recover(() => {
      throw new Error("Unexpected failure.");
    }, AbortSignal.abort());
    expect((await stat(stale)).isDirectory()).toBe(true);
    expect((await stat(stale + ".lease")).isFile()).toBe(true);
  });
});

test("recovers only a matching stale lease and leaves current workers and unrelated files intact", async () => {
  await isolated(async (root) => {
    const scratch = new BrowserWorkerScratch(root);
    const stale = await staleLease(scratch);
    const active = await scratch.create();
    await writeFile(join(root, "other.txt"), "preserve");
    await scratch.recover(() => {
      throw new Error("Unexpected failure.");
    });
    await expect(stat(stale)).rejects.toMatchObject({ code: "ENOENT" });
    await expect(stat(stale + ".lease")).rejects.toMatchObject({
      code: "ENOENT",
    });
    expect((await stat(active.profile)).isDirectory()).toBe(true);
    expect(await readFile(join(root, "other.txt"), "utf8")).toBe("preserve");
    await active.dispose();
  });
});
