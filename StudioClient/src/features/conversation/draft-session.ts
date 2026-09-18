import type { CoreApi } from "../../state/api";
import { record, text, type RecordValue } from "../../state/records";

export class DraftSessionCreation {
  private attempt?: { requestId: string; body: RecordValue };
  private started?: RecordValue;
  get settings() {
    return this.attempt?.body;
  }

  async ensure(
    api: CoreApi,
    settings: RecordValue,
    input: RecordValue,
  ): Promise<RecordValue> {
    if (this.started) return this.started;
    this.attempt ??= {
      requestId: crypto.randomUUID(),
      body: structuredClone({
        workspace_id: settings.workspace_id || null,
        execution_mode: text(settings.execution_mode, "trusted_local"),
        ...(settings.mode ? { mode: settings.mode } : {}),
        model_ref: settings.model_ref || null,
        input,
      }),
    };
    const response = await api.mutate("createSessionFromMessage", this.attempt);
    const started = record(response.data);
    if (!text(record(started.session).id) || !text(record(started.run).run_id))
      throw new Error(
        "CoreService did not return the new session and first run.",
      );
    this.started = started;
    return started;
  }
}
