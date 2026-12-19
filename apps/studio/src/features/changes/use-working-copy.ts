import { useEffect } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";

export function useWorkingCopy(copyId: string) {
  const { api, connected } = useClient();
  const copy = useQuery(
    "getWorkingCopy",
    { path: { copy_id: copyId } },
    !!copyId,
  );
  useEffect(() => {
    if (!connected || !copyId || copy.row.status !== "preparing") return;
    // Preparation jobs have no run_id, so the run event stream cannot observe them.
    const timer = setInterval(() => {
      void api
        .read("getWorkingCopy", { path: { copy_id: copyId } }, true)
        .catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [api, connected, copyId, copy.row.status]);
  return copy;
}
