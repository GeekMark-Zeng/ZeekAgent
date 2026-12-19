import { useEffect } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { Glyph } from "../../../../../packages/design-system/ui";

export interface ContextStatusView {
  endpoint: string;
  sessionId: string;
  invocationId: string;
  runId: string;
  runStatus: string;
  invocationStatus: string;
  agentName: string;
  isMain: boolean;
}

function formatTokens(tokens: number | null) {
  if (tokens === null) return "—";
  if (tokens >= 1_000_000)
    return `${(Math.round(tokens / 10_000) / 100).toFixed(2)}M`;
  if (tokens >= 1_000) return `${(Math.round(tokens / 10) / 100).toFixed(2)}K`;
  return String(tokens);
}

export function ContextStatus({ view }: { view?: ContextStatusView }) {
  const { api, connected, openAction, endpoint, selectedSessionId } =
    useClient();
  const t = useTranslation();
  const id =
    view && (view.endpoint !== endpoint || view.sessionId !== selectedSessionId)
      ? ""
      : selectedSessionId || "";
  const context = useQuery(
    "getSessionContextWindow",
    { path: { session_id: id } },
    !!id,
  );
  useEffect(() => {
    if (!id || !connected) return;
    const options = { path: { session_id: id } };
    // A session can finish while unobserved. Revalidate on return or run transition;
    // the ordinary query already owns an uncached initial request.
    if (!api.snapshot(api.key("getSessionContextWindow", options)).loaded)
      return;
    void api.read("getSessionContextWindow", options, true).catch(() => {});
  }, [api, connected, id, view?.runId, view?.runStatus]);
  const value = context.row.estimated_input_tokens;
  const tokens =
    id &&
    context.loaded &&
    !context.error &&
    context.row.status === "ready" &&
    typeof value === "number" &&
    Number.isFinite(value) &&
    value >= 0
      ? value
      : null;
  const remaining = context.row.remaining_tokens;
  const description = `${t("Session context window")}: ${tokens === null ? "\u2014" : tokens} ${t("tokens")}${typeof remaining === "number" ? ` \u00b7 ${t("Remaining input space")}: ${remaining}` : ""}`;
  return (
    <button
      aria-label={description}
      data-tooltip={description}
      aria-describedby="zeek-tooltip"
      disabled={!id}
      onClick={() =>
        openAction({
          operation: "getSessionContextWindow",
          options: { path: { session_id: id } },
        })
      }
    >
      <Glyph name="database" size={14} />
      {formatTokens(tokens)} {t("tokens")}
    </button>
  );
}
