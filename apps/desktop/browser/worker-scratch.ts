import { randomUUID } from "node:crypto";
import { lstat, mkdir, readdir, readFile, rm, rmdir, unlink, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";

const leaseName = /^(worker-([1-9]\d{0,9})-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.lease$/;

function missing(error: unknown) {
  return (error as NodeJS.ErrnoException)?.code === "ENOENT";
}

function ownerExited(pid: number) {
  try {
    process.kill(pid, 0);
    return false;
  } catch (error) {
    // An inaccessible or reused PID may still own a live browser.
    return (error as NodeJS.ErrnoException).code === "ESRCH";
  }
}

async function identity(directory: string) {
  const stat = await lstat(directory, { bigint: true });
  if (!stat.isDirectory() || stat.ino === 0n) return undefined;
  return `zeek-browser-profile-v1 ${stat.dev} ${stat.ino} ${stat.birthtimeNs}`;
}

async function release(directory: string, lease: string, expected: string) {
  try {
    if (await identity(directory) !== expected) return;
    await rm(directory, { recursive: true, force: true, maxRetries: 8, retryDelay: 100 });
  } catch (error) {
    if (!missing(error)) throw error;
  }
  await unlink(lease).catch(error => { if (!missing(error)) throw error; });
}

export class BrowserWorkerScratch {
  private readonly root: string;

  constructor(root: string) {
    this.root = resolve(root);
  }

  async recover(onFailure: () => void) {
    // Only examine our small leases. An unrelated directory or replaced filesystem object remains in place.
    const entries = await readdir(this.root, { withFileTypes: true }).catch(error => {
      if (missing(error)) return [];
      throw error;
    });
    for (const entry of entries) {
      const match = entry.isFile() && leaseName.exec(entry.name);
      if (!match || !ownerExited(Number(match[2]))) continue;
      const lease = join(this.root, entry.name);
      try {
        const file = await lstat(lease);
        if (!file.isFile() || file.size > 128) continue;
        const expected = await readFile(lease, "utf8");
        if (/^zeek-browser-profile-v1 \d+ \d+ \d+$/.test(expected))
          await release(join(this.root, match[1]), lease, expected);
      } catch (error) {
        if (!missing(error)) onFailure();
      }
    }
  }

  async create() {
    await mkdir(this.root, { recursive: true });
    const directory = join(this.root, `worker-${process.pid}-${randomUUID()}`);
    const lease = directory + ".lease";
    const profile = join(directory, "profile");
    await mkdir(directory);
    let expected: string;
    try {
      const actual = await identity(directory);
      if (!actual) throw new Error("Could not identify the private Chromium directory.");
      expected = actual;
      await writeFile(lease, expected, { flag: "wx" });
    } catch (error) {
      await rmdir(directory);
      throw error;
    }
    const dispose = () => release(directory, lease, expected);
    try {
      await mkdir(profile);
    } catch (error) {
      await dispose();
      throw error;
    }
    return { profile, dispose };
  }
}
