import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";
import { Button, IconButton } from "../../../../../packages/design-system/ui";

export function useCursorPage(
  operation:
    | "listRunUnknownOperations"
    | "listHyperMemories"
    | "listHyperConversations"
    | "listHyperConversationTurns"
    | "listHyperObjectives"
    | "getHyperObjectiveContext"
    | "getHyperRestoreReview"
    | "listHyperRestoreFiles"
    | "listHyperContextSources"
    | "listHyperContextInputPassages"
    | "listHyperWorkspaces"
    | "listHyperAdoptionCandidates"
    | "listHyperTargetResolutions"
    | "listHyperAgents"
    | "listHyperTasks"
    | "listHyperRequirements"
    | "listHyperDeliveryOutcomes"
    | "listHyperJointAttempts"
    | "listHyperNotifications"
    | "listHyperNotificationSources"
    | "listHyperTaskInstructions"
    | "listHyperTaskReports"
    | "listHyperWorkspaceActivity"
    | "listHyperTaskDependencies",
  filters: Record<string, string | boolean | number>,
  path?: Record<string, string>,
  enabled = true,
) {
  const [trail, setTrail] = useState<string[]>([]);
  const first = useCallback(() => setTrail(current => current.length ? [] : current), []);
  const cursor = trail.at(-1);
  const { api } = useClient();
  const options = {
    ...(path && { path }),
    query: { limit: 50, ...filters, ...(cursor && { cursor }) },
  };
  const key = api.key(operation, options);
  const page = useQuery(operation, options, enabled);
  useEffect(() => () => api.evict(operation, options), [api, key]);
  const next = text(page.row.next_cursor);
  return {
    ...page,
    first,
    number: trail.length + 1,
    previous: trail.length ? () => setTrail(trail.slice(0, -1)) : undefined,
    next:
      next && !trail.includes(next)
        ? () => setTrail([...trail, next])
        : undefined,
  };
}

export function Pager({
  page,
}: {
  page: Pick<ReturnType<typeof useCursorPage>, "number" | "previous" | "next">;
}) {
  if (!page.previous && !page.next) return null;
  return (
    <div className="hyper-pager">
      <IconButton
        icon="back"
        label="Previous page"
        disabled={!page.previous}
        onClick={page.previous}
      />
      <span>{page.number}</span>
      <IconButton
        icon="right"
        label="Next page"
        disabled={!page.next}
        onClick={page.next}
      />
    </div>
  );
}

export function PageMessage({
  page,
  empty,
}: {
  page: ReturnType<typeof useCursorPage>;
  empty: string;
}) {
  const t = useTranslation();
  if (page.error)
    return (
      <div className="hyper-empty" role="alert">
        <p>{page.error.message}</p>
        <Button
          icon="refresh"
          onClick={() => void page.reload().catch(() => {})}
        >
          Retry
        </Button>
      </div>
    );
  if (!page.loaded)
    return (
      <p className="hyper-empty" role="status">
        {t("Loading…")}
      </p>
    );
  return page.rows.length ? null : <p className="hyper-empty">{t(empty)}</p>;
}
