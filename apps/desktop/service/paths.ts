import { lstatSync, realpathSync } from "node:fs";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { failure } from "../transport/errors";

const serviceMarkers = [
  "restore.pending.json",
  ...["zeek.db", "native.sqlite3"].flatMap((name) => [
    name,
    name + "-wal",
    name + "-shm",
    name + "-journal",
  ]),
];

// Check the nearest existing directory before Electron takes its instance
// lock. An absent child of an existing database is not a fresh profile.
function insideServiceStorage(profile: string) {
  let path = resolve(profile);
  while (!lstatSync(path, { throwIfNoEntry: false })) {
    const parent = dirname(path);
    if (parent === path) throw new Error("Profile volume unavailable.");
    path = parent;
  }
  path = realpathSync.native(path);
  if (!lstatSync(path).isDirectory()) throw new Error("Profile path is not a directory.");
  for (;;) {
    if (serviceMarkers.some((name) => lstatSync(join(path, name), { throwIfNoEntry: false })))
      return true;
    const parent = dirname(path);
    if (parent === path) return false;
    path = parent;
  }
}

function requireProfileRoot(profile: string) {
  if (!isAbsolute(profile))
    throw failure("invalid_profile", "STUDIO_PROFILE_DIR must be an absolute directory.");
  let inside: boolean;
  try {
    inside = insideServiceStorage(profile);
  } catch {
    throw failure(
      "invalid_profile",
      "STUDIO_PROFILE_DIR must point to an accessible Studio profile root directory.",
    );
  }
  if (inside)
    throw failure(
      "invalid_profile",
      "STUDIO_PROFILE_DIR points into CoreService storage. Choose the Studio profile root containing core or core-dev, " +
        "or use a separate empty directory.",
    );
}

export interface ServicePaths {
  runtime: string;
  dataDir: string;
  logPath: string;
  configPath: string;
  diagnosticPath: string;
  userData: string;
}
export function servicePaths(input: {
  localData: string;
  config: string;
  resources: string;
  packaged: boolean;
  profile?: string;
}): ServicePaths {
  if (input.profile) requireProfileRoot(input.profile);
  const local = input.profile || join(input.localData, "dev.zeekagent.studio");
  const config = input.profile || join(input.config, "dev.zeekagent.studio");
  const name = input.packaged ? "core" : "core-dev";
  return {
    runtime: join(input.resources, "core-runtime"),
    dataDir: join(local, name),
    logPath: join(local, "logs", `${name}.log`),
    configPath: join(config, "connection.json"),
    diagnosticPath: join(
      local,
      "logs",
      input.packaged ? "studio.log" : "studio-dev.log",
    ),
    userData: join(local, input.packaged ? "electron" : "electron-dev"),
  };
}
