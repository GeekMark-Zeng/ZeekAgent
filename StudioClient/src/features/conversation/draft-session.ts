import type { CoreApi } from "../../../packages/client-core/api";
import { ServiceError } from "../../../packages/client-sdk/protocol";
import { record, text, type RecordValue } from "../../../packages/client-core/records";

function creationWasRejected(error: unknown): boolean {
  if (!(error instanceof ServiceError)) return false;
  const { status, code, details } = error.detail;
  if (["idempotency_conflict", "operation_result_unknown"].includes(code))
    return false;
  if (
    [400, 401, 403, 404, 405, 406, 410, 412, 413, 415, 422, 428, 429].includes(
      status ?? 0,
    )
  )
    return true;
  // Rust preserves service diagnostics under details.service. This preflight
  // rejection means no session was accepted, despite its HTTP 503 status.
  const required = record(record(details).service).configuration_required;
  return (
    status === 503 &&
    ((code === "dependency_unavailable" && required === "model_ref") ||
      (code === "credential_unavailable" && required === "credential_ref"))
  );
}

export class DraftSessionCreation {
  private attempt?: { requestId: string; body: RecordValue };
  private started?: RecordValue;
  private gone?: ServiceError;
  get retired() {
    return !!this.gone;
  }
  get settings() {
    return this.attempt?.body;
  }

  async ensure(
    api: CoreApi,
    settings: RecordValue,
    input: RecordValue,
  ): Promise<RecordValue> {
    if (this.gone) throw this.gone;
    if (this.started) return this.started;
    this.attempt ??= {
      requestId: crypto.randomUUID(),
      body: structuredClone({
        workspace_id: settings.workspace_id || null,
        execution_mode: text(settings.execution_mode, "trusted_local"),
        model_ref: settings.model_ref || null,
        reasoning_effort: settings.reasoning_effort || null,
        permission_level: text(settings.permission_level, "workspace_full"),
        ...(settings.harness_mode ? { harness_mode: settings.harness_mode } : {}),
        ...(settings.verification_strategy
          ? { verification_strategy: settings.verification_strategy }
          : {}),
        input,
      }),
    };
    let response;
    try {
      response = await api.mutate("createSessionFromMessage", this.attempt);
    } catch (error) {
      if (error instanceof ServiceError && error.detail.status === 410)
        this.gone = error;
      if (creationWasRejected(error)) this.attempt = undefined;
      throw error;
    }
    const started = record(response.data);
    if (!text(record(started.session).id) || !text(record(started.run).run_id))
      throw new Error(
        "CoreService did not return the new session and first run.",
      );
    this.started = started;
    return started;
  }
}
