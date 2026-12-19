import { isAbsolute, join } from "node:path";
import { failure } from "../transport/errors";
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
  if (input.profile && !isAbsolute(input.profile))
    throw failure(
      "invalid_profile",
      "STUDIO_PROFILE_DIR must be an absolute directory.",
    );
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
