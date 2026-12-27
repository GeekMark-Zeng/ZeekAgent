import { useEffect, useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { RunningSpinner } from "./RunningSpinner";

export function SessionActivityIndicator({ id }: { id: string }) {
  const { api, selectedSessionId, page } = useClient();
  const activity = api.sessionActivity;
  const state = useSyncExternalStore(activity.subscribe, () =>
    activity.snapshot(id),
  );
  const viewed = page === "sessions" && selectedSessionId === id;
  const t = useTranslation();
  useEffect(() => {
    activity.view(page === "sessions" ? selectedSessionId : "");
  }, [activity, page, selectedSessionId]);
  const running = ["queued", "running", "cancelling"].includes(
    state?.status || "",
  );
  const unread = state?.unread && !viewed;
  if (!running && !unread) return null;
  const label = t(running ? "Running"
    : state?.status === "failed" ? "Task incomplete, unread"
    : state?.status === "cancelled" ? "Cancelled, unread"
    : "Completed, unread");
  return running ? (
    <RunningSpinner label={label} className="session-running" size={14} />
  ) : (
    <span
      className="session-unread"
      role="img"
      aria-label={label}
      data-tooltip={label}
    />
  );
}
