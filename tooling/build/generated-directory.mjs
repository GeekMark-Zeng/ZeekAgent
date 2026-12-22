import { cpSync, existsSync, lstatSync, mkdtempSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";

function renameGenerated(from, to) {
  // Windows scanners can briefly hold newly copied runtime files open.
  for (let attempt = 0; ; attempt++) {
    try {
      renameSync(from, to);
      return;
    } catch (error) {
      if (attempt >= 50 || !["EPERM", "EACCES", "EBUSY"].includes(error.code))
        throw error;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 100);
    }
  }
}

export function assertRuntimeStopped(destination) {
  if (!existsSync(destination) || process.platform !== "win32") return;
  const target = realpathSync(destination).toLowerCase() + sep;
  const result = spawnSync(
    "powershell.exe",
    [
      "-NoProfile",
      "-NonInteractive",
      "-Command",
      "$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process | Select-Object -ExpandProperty ExecutablePath) | ConvertTo-Json -Compress",
    ],
    { encoding: "utf8", windowsHide: true, timeout: 15000 },
  );
  if (result.error || result.status !== 0)
    throw new Error(
      "Cannot verify runtime process ownership. Close Studio before rebuilding.",
    );
  const paths = JSON.parse(result.stdout || "[]");
  if (
    []
      .concat(paths)
      .some(
        (path) =>
          typeof path === "string" && path.toLowerCase().startsWith(target),
      )
  )
    throw new Error(
      "The generated runtime is running. Close Studio and wait for its processes to exit before rebuilding.",
    );
}

function checkedTarget(destination, allowedRoot) {
  const target = resolve(destination);
  const root = realpathSync(allowedRoot);
  const parent = realpathSync(dirname(target));
  if (
    !target.startsWith(resolve(allowedRoot) + sep) ||
    (parent !== root && !parent.startsWith(root + sep))
  )
    throw new Error("Generated destination is outside its allowed root.");
  return target;
}

function identity(directory) {
  const info = lstatSync(directory, { bigint: true, throwIfNoEntry: false });
  if (!info) return null;
  if (!info.isDirectory() || realpathSync(directory) !== directory || !info.ino)
    throw new Error("Generated runtime requires an ordinary directory.");
  return info.dev + ":" + info.ino;
}

function changed() {
  return new Error("The runtime publication state changed. Preserve both directories for review.");
}

function retire(slot, expected) {
  if (identity(slot) !== expected) throw changed();
  // A single rename commits the decision. A crash during cleanup cannot
  // make the following launch roll back a verified installation.
  const obsolete = slot + ".finished-" + randomUUID();
  renameGenerated(slot, obsolete);
  rmSync(obsolete, { recursive: true, force: true });
}

function restore(target, state) {
  const slot = target + ".swap";
  const old = join(slot, "original");
  const staged = join(slot, "staged");
  if (identity(slot) !== state.slot) throw changed();
  const current = identity(target);
  if (current === state.staged) {
    if (identity(staged) || identity(old) !== state.original) throw changed();
    assertRuntimeStopped(target);
    renameGenerated(target, staged);
  } else if (current && current !== state.original) {
    throw changed();
  }
  if (identity(staged) !== state.staged) throw changed();
  if (state.original && !identity(target)) {
    if (identity(old) !== state.original) throw changed();
    renameGenerated(old, target);
  }
  if (identity(target) !== state.original || identity(old)) throw changed();
  retire(slot, state.slot);
}

// The journal contains only physical identities. Never follow a path or
// execute a program from this record. An active or ambiguous writer wins.
export function recoverGeneratedDirectory(destination, allowedRoot) {
  const target = checkedTarget(destination, allowedRoot);
  const slot = target + ".swap";
  const owned = identity(slot);
  if (!owned) return false;
  const record = join(slot, "owner.json");
  const info = lstatSync(record);
  if (!info.isFile() || info.nlink !== 1 || info.size > 512) throw changed();
  const state = JSON.parse(readFileSync(record, "utf8"));
  if (state.version !== 1 || state.slot !== owned ||
      !Number.isSafeInteger(state.pid) || state.pid < 1 ||
      typeof state.staged !== "string" ||
      (state.original !== null && typeof state.original !== "string") ||
      state.original === state.staged) throw changed();
  try {
    process.kill(state.pid, 0);
    throw new Error("Another runtime publication is in progress.");
  } catch (error) {
    if (error.code !== "ESRCH") throw error;
  }
  restore(target, state);
  return true;
}

export function replaceGeneratedDirectory(source, destination, allowedRoot, checks = {}) {
  const target = checkedTarget(destination, allowedRoot);
  recoverGeneratedDirectory(target, allowedRoot);
  const original = identity(target);
  assertRuntimeStopped(target);
  const slot = target + ".swap";
  const pending = mkdtempSync(target + ".preparing-");
  const staged = join(pending, "staged");
  let published = false;
  try {
    cpSync(source, staged, { recursive: true });
    const state = { version: 1, pid: process.pid, slot: identity(pending), original, staged: identity(staged) };
    writeFileSync(join(pending, "owner.json"), JSON.stringify(state), { flag: "wx", flush: true });
    renameGenerated(pending, slot);
    published = true;
    try {
      assertRuntimeStopped(target);
      checks.beforeSwap?.();
      if (identity(target) !== original || identity(slot) !== state.slot) throw changed();
      if (original) renameGenerated(target, join(slot, "original"));
      renameGenerated(join(slot, "staged"), target);
      if (identity(target) !== state.staged) throw changed();
      checks.verifyInstalled?.(target);
    } catch (error) {
      restore(target, state);
      throw error;
    }
    retire(slot, state.slot);
  } finally {
    if (!published) rmSync(pending, { recursive: true, force: true });
  }
}
