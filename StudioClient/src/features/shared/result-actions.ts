import type { ActionDialog } from "../../state/client-context";
import type { OperationId } from "../../contracts/operation-types";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
export function previewAction(
  operation: OperationId,
  result: RecordValue,
  path: Record<string, string>,
  input: RecordValue = {},
): ActionDialog | null {
  const previewId = text(result.preview_id) || text(result.id);
  if (operation === "compressContext" && result.preview_id)
    return {
      operation: "compressContext",
      title: "Apply reviewed compression",
      options: {
        path,
        headers: versionHeaders({ version: result.context_version }),
      },
      initial: {
        action: "apply",
        expected_context_version: result.context_version,
        preview_id: previewId,
      },
      lockedFields: ["action", "expected_context_version", "preview_id"],
      lockVersion: true,
    };
  if (operation === "previewFork")
    return {
      operation: "createFork",
      title: "Create branch from preview",
      options: { path },
      initial: {
        preview_id: previewId,
        history_prefix_hash: result.history_prefix_hash,
        file_snapshot_ref: result.file_snapshot_ref ?? null,
        title: "",
      },
      lockedFields: ["preview_id", "history_prefix_hash"],
      fieldChoices: {
        file_snapshot_ref: [
          ...new Set([
            null,
            result.file_snapshot_ref,
            ...(Array.isArray(result.available_snapshot_ids)
              ? result.available_snapshot_ids
              : []),
          ]),
        ].filter(
          (value): value is string | null =>
            value === null || typeof value === "string",
        ),
      },
    };
  if (operation === "previewShare")
    return {
      operation: "createShare",
      title: "Publish reviewed share",
      options: { path },
      initial: {
        preview_id: previewId,
        content_digest: result.content_digest,
        visibility: result.visibility,
        credential_ref: "",
      },
      lockedFields: ["preview_id", "content_digest", "visibility"],
    };
  if (operation === "previewResume")
    return {
      operation: "resumeRun",
      title: "Replay reviewed checkpoint",
      options: {
        path: { run_id: text(result.source_run_id) || path.run_id },
        headers: versionHeaders({ version: result.source_version }),
      },
      initial: {
        preview_id: previewId,
        impact_digest: result.impact_digest,
        expected_version: result.source_version,
        expected_generation:
          input.expected_generation ?? result.checkpoint_generation,
        checkpoint_ref: result.checkpoint_ref,
        action: "replay",
      },
      lockedFields: [
        "preview_id",
        "impact_digest",
        "expected_version",
        "expected_generation",
        "checkpoint_ref",
        "action",
      ],
      lockVersion: true,
    };
  if (
    ["planSkillImport", "planPluginImport", "getInstallationPlan"].includes(
      operation,
    )
  )
    return {
      operation: "executeInstallationPlan",
      title: "Install reviewed components",
      options: {
        path: { plan_id: text(result.id) },
        headers: versionHeaders(result),
      },
      initial: { expected_version: result.version, plan_digest: result.digest },
      lockedFields: ["expected_version", "plan_digest"],
      lockVersion: true,
    };
  return null;
}
export function previewBlocked(result: RecordValue, now = Date.now()): string {
  if (
    typeof result.expires_at === "string" &&
    Date.parse(result.expires_at) <= now
  )
    return "This preview expired. Generate a new preview.";
  if (
    [
      "awaiting_approval",
      "executing",
      "completed",
      "failed",
      "expired",
    ].includes(text(result.status))
  )
    return result.status === "awaiting_approval"
      ? "Resolve the pending approvals before continuing."
      : "This plan is no longer ready to execute.";
  return "";
}
export function lockedBody(
  body: unknown,
  initial: unknown,
  fields: string[] = [],
): unknown {
  return fields.length
    ? {
        ...record(body),
        ...Object.fromEntries(fields.map((key) => [key, record(initial)[key]])),
      }
    : body;
}
