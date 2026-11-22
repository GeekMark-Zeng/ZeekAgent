import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../state/records";
import { captureConnection } from "../../state/service-scope";
import { Glyph } from "../../ui";

export function CoordinationAttribution({ message }: { message: RecordValue }) {
  const t = useTranslation();
  const client = useClient();
  const current = useRef(client);
  current.current = client;
  const pending = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const session = client.selectedSessionId;
  const id = text(message.id), digest = text(message.content_digest), version = number(message.version);
  const [parent, instruction] = Array.isArray(message.source_ids) ? message.source_ids : [];
  useEffect(() => {
    setBusy(false);
    setError("");
    return () => { pending.current?.abort(); pending.current = null; };
  }, [session, id, version, digest]);
  if (!id || !digest || !version || !parent || !instruction || message.agent_name !== "HyperAgent" ||
      !session || session !== message.session_id) {
    return <header className="muted small">{t("Assigned by HyperAgent")}</header>;
  }
  async function open() {
    if (pending.current) return;
    const request = new AbortController();
    pending.current = request;
    const connected = captureConnection(client);
    const visible = () => !request.signal.aborted && connected(current.current) &&
      current.current.page === "sessions" && current.current.selectedSessionId === session;
    setBusy(true);
    setError("");
    try {
      const source = record(await client.api.read("getHyperInstructionSource", {
        path: { session_id: session, message_id: id }, query: { message_version: version, message_digest: digest },
      }, true));
      if (!visible()) return;
      if (source.input_id !== parent || !text(source.objective_id) || !text(source.database_epoch) ||
          number(source.input_revision) < 1) throw new Error("Original coordination request unavailable.");
      current.current.navigate("hyperagent", { objectiveId: text(source.objective_id), inputId: text(source.input_id),
        revision: number(source.input_revision), databaseEpoch: text(source.database_epoch) });
    } catch (cause) {
      if (visible()) setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      if (pending.current === request) {
        pending.current = null;
        setBusy(false);
      }
    }
  }
  return <header className="coordination-attribution">
    <button type="button" onClick={() => void open()} aria-disabled={busy} aria-busy={busy}
      aria-label={t("Assigned by HyperAgent") + " · " + t("Open original coordination request")}
      title={t("Open original coordination request")}>
      <Glyph name="tower" size={14} />{t("Assigned by HyperAgent")}<Glyph name="right" size={12} />
    </button>
    {error && <span role="alert">{t(error)}</span>}
  </header>;
}
