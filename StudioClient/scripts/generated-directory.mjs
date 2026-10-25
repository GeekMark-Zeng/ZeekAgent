import { cpSync, existsSync, realpathSync, renameSync, rmSync } from "node:fs";
import { dirname, resolve, sep } from "node:path";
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

export function replaceGeneratedDirectory(source, destination, allowedRoot) {
  const target = resolve(destination);
  const root = realpathSync(allowedRoot);
  const parent = realpathSync(dirname(target));
  if (
    !target.startsWith(resolve(allowedRoot) + sep) ||
    (parent !== root && !parent.startsWith(root + sep))
  )
    throw new Error("Generated destination is outside its allowed root.");
  if (existsSync(target) && realpathSync(target) !== target)
    throw new Error("Generated destination cannot be a linked directory.");
  assertRuntimeStopped(target);
  const prepared = target + ".prepared-" + randomUUID();
  const retired = target + ".retired-" + randomUUID();
  let moved = false;
  try {
    cpSync(source, prepared, { recursive: true });
    assertRuntimeStopped(target);
    if (existsSync(target)) {
      renameGenerated(target, retired);
      moved = true;
    }
    try {
      renameGenerated(prepared, target);
    } catch (error) {
      if (moved) renameGenerated(retired, target);
      throw error;
    }
    if (moved) rmSync(retired, { recursive: true, force: true });
  } finally {
    rmSync(prepared, { recursive: true, force: true });
  }
}
