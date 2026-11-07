import { useEffect, useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { useTranslation } from "../../i18n";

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
  const label = t(running ? "Running" : "Completed, unread");
  return (
    <span
      className={running ? "session-running" : "session-unread"}
      role="img"
      aria-label={label}
      data-tooltip={label}
    />
  );
}
