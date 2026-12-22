import { ServiceError } from "../client-sdk/protocol";

export function connectionMaintenance(error: unknown) {
  if (!(error instanceof ServiceError) || error.code !== "sidecar_database_incompatible") return null;
  const details = error.detail.details;
  if (!details || typeof details !== "object" || !("migration_help_command" in details)) return null;

  const command = details.migration_help_command;
  if (typeof command !== "string" ||
    !/^& '(?:[^'\r\n]|'')+[\\/]zeekagent-migrate\.exe' --help$/.test(command)) return null;
  return { command, reason: "Review the local database before starting Studio." };
}
