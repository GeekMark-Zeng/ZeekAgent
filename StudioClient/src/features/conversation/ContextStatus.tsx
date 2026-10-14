import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { Glyph } from "../../ui";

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
  const { openAction, endpoint, selectedSessionId } = useClient();
  const t = useTranslation();
  const current =
    view?.endpoint === endpoint && view.sessionId === selectedSessionId
      ? view
      : undefined;
  const id = current?.sessionId ? current.invocationId : "";
  const context = useQuery(
    "getInvocationContext",
    { path: { invocation_id: id } },
    !!id,
  );
  const value = context.row.estimated_input_tokens;
  const tokens =
    id &&
    context.loaded &&
    !context.error &&
    context.row.kind !== "projection" &&
    typeof value === "number" &&
    Number.isFinite(value) &&
    value >= 0
      ? value
      : null;
  const label = [
    t(current?.isMain === false ? "Subagent context" : "Main Agent context"),
    current?.agentName,
  ]
    .filter(Boolean)
    .join(" · ");
  const description = `${label}: ${tokens === null ? "—" : tokens} ${t("tokens")}`;
  return (
    <button
      aria-label={description}
      data-tooltip={description}
      aria-describedby="zeek-tooltip"
      disabled={!id}
      onClick={() =>
        openAction({
          operation: "getInvocationContext",
          options: { path: { invocation_id: id } },
        })
      }
    >
      <Glyph name="database" size={14} />
      {formatTokens(tokens)} {t("tokens")}
    </button>
  );
}
