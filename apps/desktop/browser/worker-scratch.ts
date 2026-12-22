import { randomUUID } from "node:crypto";
import {
  lstat,
  mkdir,
  readdir,
  readFile,
  rm,
  rmdir,
  unlink,
  writeFile,
} from "node:fs/promises";
import { dirname, join, parse, resolve, sep } from "node:path";

const leaseName =
  /^(worker-([1-9]\d{0,9})-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.lease$/;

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

// Walk only plain directories. Creating the entire path recursively first
// would let a junction redirect the profile before the worker can check it.
async function verifyRoot(root: string, create = false) {
  let path = parse(root).root;
  if (process.platform === "win32" && !/^[a-z]:\\$/i.test(path))
    throw new Error("Preview storage requires a local directory.");
  let token: string | undefined;
  for (const part of root.slice(path.length).split(sep)) {
    if (!part) continue;
    path = join(path, part);
    try {
      token = await identity(path);
    } catch (error) {
      if (!missing(error)) throw error;
      if (!create) return;
      await mkdir(path, { mode: 0o700 }).catch((error) => {
        if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
      });
      token = await identity(path);
    }
    if (!token)
      throw new Error("Preview storage cannot follow a linked directory.");
  }
  return token;
}

async function leaseContents(lease: string) {
  const file = await lstat(lease);
  if (!file.isFile() || file.nlink !== 1 || file.size > 128) return;
  const value = await readFile(lease, "utf8");
  if (/^zeek-browser-profile-v1 \d+ \d+ \d+$/.test(value)) return value;
}

async function release(
  directory: string,
  lease: string,
  expected: string,
  owner: string,
  signal?: AbortSignal,
) {
  const owned = async () =>
    (await verifyRoot(dirname(directory))) === owner &&
    (await leaseContents(lease)) === expected &&
    !signal?.aborted;
  try {
    if (!(await owned())) return;
    if ((await identity(directory)) !== expected) return;
    await rm(directory, {
      recursive: true,
      force: true,
      maxRetries: 8,
      retryDelay: 100,
    });
  } catch (error) {
    if (!missing(error)) throw error;
  }
  try {
    if (await owned()) await unlink(lease);
  } catch (error) {
    if (!missing(error)) throw error;
  }
}

export class BrowserWorkerScratch {
  private readonly root: string;

  constructor(root: string) {
    this.root = resolve(root);
  }

  async recover(onFailure: () => void, signal?: AbortSignal) {
    if (signal?.aborted) return;
    const owner = await verifyRoot(this.root);
    if (!owner || signal?.aborted) return;
    // Only examine our small leases. An unrelated directory or replaced filesystem object remains in place.
    const entries = await readdir(this.root, { withFileTypes: true }).catch(
      (error) => {
        if (missing(error)) return [];
        throw error;
      },
    );
    for (const entry of entries) {
      if (signal?.aborted) return;
      const match = entry.isFile() && leaseName.exec(entry.name);
      if (!match || !ownerExited(Number(match[2]))) continue;
      const lease = join(this.root, entry.name);
      try {
        const expected = await leaseContents(lease);
        if (expected)
          await release(
            join(this.root, match[1]),
            lease,
            expected,
            owner,
            signal,
          );
      } catch (error) {
        if (!missing(error)) onFailure();
      }
    }
  }

  async create() {
    const owner = await verifyRoot(this.root, true);
    if (!owner) throw new Error("Could not identify the private preview root.");
    const directory = join(this.root, `worker-${process.pid}-${randomUUID()}`);
    const lease = directory + ".lease";
    const profile = join(directory, "profile");
    await mkdir(directory, { mode: 0o700 });
    let expected: string;
    try {
      const actual = await identity(directory);
      if (!actual || (await identity(this.root)) !== owner)
        throw new Error("Could not identify the private Chromium directory.");
      expected = actual;
      await writeFile(lease, expected, { flag: "wx", mode: 0o600 });
    } catch (error) {
      if ((await verifyRoot(this.root)) === owner) await rmdir(directory);
      throw error;
    }
    const dispose = () => release(directory, lease, expected, owner);
    try {
      await mkdir(profile, { mode: 0o700 });
    } catch (error) {
      await dispose();
      throw error;
    }
    return { profile, dispose };
  }
}
