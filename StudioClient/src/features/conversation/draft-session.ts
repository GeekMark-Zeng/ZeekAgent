import type { CoreApi } from "../../state/api";
import { record, text, type RecordValue } from "../../state/records";

export function initialSessionTitle(message: string, fallback: string): string {
  const line =
    message
      .split(/\r?\n/)
      .find((line) => line.trim() && !line.trim().startsWith("```")) || "";
  const clean = line
    .replace(/^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+)/u, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!clean) return fallback;
  const units = [
    ...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(
      clean,
    ),
  ].map((item) => item.segment);
  if (units.length <= 40) return clean;
  const prefix = units.slice(0, 39).join("");
  const boundary = prefix.lastIndexOf(" ");
  return `${boundary >= 22 ? prefix.slice(0, boundary) : prefix}\u2026`;
}

export class DraftSessionCreation {
  private attempt?: { requestId: string; body: RecordValue };
  private session?: RecordValue;
  get settings() {
    return this.attempt?.body;
  }

  async ensure(
    api: CoreApi,
    settings: RecordValue,
    title: string,
  ): Promise<RecordValue> {
    if (this.session) return this.session;
    this.attempt ??= {
      requestId: crypto.randomUUID(),
      body: {
        workspace_id: settings.workspace_id || null,
        execution_mode: text(settings.execution_mode, "trusted_local"),
        title,
        ...(settings.mode ? { mode: settings.mode } : {}),
        model_ref: settings.model_ref || null,
      },
    };
    const response = await api.mutate("createSession", this.attempt);
    const session = record(response.data);
    if (!text(session.id))
      throw new Error("CoreService did not return a session identifier.");
    this.session = session;
    return session;
  }
}
