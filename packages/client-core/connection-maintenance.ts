import { ServiceError } from "../client-sdk/protocol";

export function connectionMaintenance(error: unknown) {
  if (!(error instanceof ServiceError)) return null;
  const details = error.detail.details;
  if (
    !details ||
    typeof details !== "object" ||
    !("maintenance_command" in details) ||
    typeof details.maintenance_command !== "string" ||
    !details.maintenance_command.trim()
  ) return null;

  const command = details.maintenance_command;
  switch (error.code) {
    case "sidecar_database_upgrade_required":
      return { command, reason: "The local database needs an offline upgrade." };
    case "sidecar_database_compaction_required":
      return { command, reason: "The local database needs offline compaction." };
    default:
      return null;
  }
}
