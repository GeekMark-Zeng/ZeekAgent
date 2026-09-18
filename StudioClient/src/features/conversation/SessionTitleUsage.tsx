import { useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { DataView } from "../shared/DataView";

export function SessionTitleUsage({ sessionId }: { sessionId: string }) {
  const { api } = useClient();
  const started = useSyncExternalStore(api.subscribe, () =>
    api.sessionStart(sessionId),
  );
  if (!started || !Object.hasOwn(started, "title_usage")) return null;
  return (
    <details className="context-raw-diagnostics">
      <summary>Title generation usage</summary>
      <p className="muted small">
        Separate from run usage. Unreported values remain unknown. Available for
        sessions started during this connection.
      </p>
      <DataView value={started.title_usage} />
    </details>
  );
}
