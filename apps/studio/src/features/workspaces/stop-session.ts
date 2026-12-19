import type { RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import type { CoreApi } from "../../../../../packages/client-core/api";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";

export class SessionStopBlocked extends Error {}

export async function stopSessionWork(
  api: CoreApi,
  sessionId: string,
  options: RequestOptions,
  show: (resources: RecordValue[]) => void,
  current: () => boolean,
) {
  let state = record((await api.mutate("stopSession", options)).data);
  const deadline = Date.now() + 30_000;
  while (current()) {
    const resources = records(state.resources);
    show(resources);
    if (state.can_delete === true) return;
    if (
      resources.some((row) =>
        ["unknown", "recovery_required"].includes(text(row.status)),
      )
    )
      throw new SessionStopBlocked(
        "Stop requested. Reconcile the unknown results before deleting this session.",
      );
    if (Date.now() >= deadline)
      throw new SessionStopBlocked(
        "Some work has not stopped yet. The session was kept; review its status and retry.",
      );
    await new Promise((resolve) => setTimeout(resolve, 500));
    if (!current()) break;
    state = record(
      await api.read(
        "getSessionActivity",
        { path: { session_id: sessionId } },
        true,
      ),
    );
  }
  throw new Error(
    "The service connection changed. The session was not deleted.",
  );
}
