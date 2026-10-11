import { useEffect, useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, text } from "../../state/records";
import { Glyph } from "../../ui";

export function MainContextStatus({ sessionId }: { sessionId: string }) {
  const { api, connected, openAction } = useClient();
  const t = useTranslation();
  const latest = useQuery(
    "getSessionContext",
    { path: { session_id: sessionId } },
    !!sessionId,
  );
  const observedId = text(latest.row.invocation_id);
  const [mainId, setMainId] = useState("");
  useEffect(() => {
    let disposed = false;
    if (!observedId || latest.error) {
      setMainId("");
      return;
    }
    const resolve = async () => {
      const seen = new Set<string>();
      let current = observedId;
      let runId = "";
      while (current && !seen.has(current) && seen.size < 64) {
        seen.add(current);
        const options = { path: { invocation_id: current } };
        const cached = api.snapshot(api.key("getInvocation", options));
        if (!connected && (!cached.loaded || cached.error)) return "";
        const invocation = record(await api.read("getInvocation", options));
        if (text(invocation.id) !== current) return "";
        const owner = text(invocation.run_id);
        if (!owner || (runId && runId !== owner)) return "";
        runId = owner;
        const parent = text(invocation.parent_id);
        if (!parent) return invocation.kind === "main_agent" ? current : "";
        current = parent;
      }
      return "";
    };
    void resolve().then(
      (id) => {
        if (!disposed) setMainId(id);
      },
      () => {
        if (!disposed) setMainId("");
      },
    );
    return () => {
      disposed = true;
    };
  }, [api, connected, observedId, latest.error]);
  const context = useQuery(
    "getInvocationContext",
    { path: { invocation_id: mainId } },
    !!sessionId && !!mainId,
  );
  const tokens =
    !context.error && mainId ? context.row.estimated_input_tokens : null;
  const count = typeof tokens === "number" ? String(tokens) : "—";
  return (
    <button
      aria-label={`${t("Main Agent context")}: ${count} ${t("tokens")}`}
      data-tooltip={t("Main Agent context")}
      disabled={!mainId}
      onClick={() =>
        openAction({
          operation: "getInvocationContext",
          options: { path: { invocation_id: mainId } },
        })
      }
    >
      <Glyph name="database" size={14} />
      {count} {t("tokens")}
    </button>
  );
}
