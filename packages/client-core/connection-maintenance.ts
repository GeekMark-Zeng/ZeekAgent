import { ServiceError } from "../client-sdk/protocol";

export function connectionMaintenance(error: unknown) {
  if (!(error instanceof ServiceError) || error.code !== "sidecar_database_incompatible") return null;
  const details = error.detail.details;
  if (!details || typeof details !== "object" || !("migration_help_command" in details)) return null;

  const command = details.migration_help_command;
  if (typeof command !== "string" ||
    !/^& '(?:[^'\r\n]|'')+[\\/]zeekagent-migrate\.exe' --help$/.test(command)) return null;
  const state = "database_state" in details ? details.database_state : null;
  if (state === "legacy") {
    return {
      command,
      reason: "This database needs offline migration.",
      guidance: "Close Studio and migrate the existing zeek.db to the Rust service before reconnecting. Your original data is intact.",
    };
  }
  if (state === "paired") {
    return {
      command,
      reason: "Check the offline migration status.",
      guidance: "Studio could not open the paired database. Keep both directories and check the activation status before reconnecting.",
    };
  }
  return { command, reason: "Review the local database before starting Studio.", guidance: null };
}
