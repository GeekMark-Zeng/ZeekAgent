import { useEffect, useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { ServiceError } from "../../bridge/protocol";

function watchForeground(change: () => void) {
  window.addEventListener("focus", change);
  window.addEventListener("blur", change);
  document.addEventListener("visibilitychange", change);
  return () => {
    window.removeEventListener("focus", change);
    window.removeEventListener("blur", change);
    document.removeEventListener("visibilitychange", change);
  };
}
const foreground = () => document.visibilityState === "visible" && document.hasFocus();

export function useReadConversation(chat: string, goal: string, epoch: string, token: string, displayed: boolean) {
  const { api, connected } = useClient();
  const active = useSyncExternalStore(watchForeground, foreground);
  useEffect(() => {
    if (!active || !connected || !chat || !token || !displayed) return;
    let disposed = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let backoff = 2000;
    const key = crypto.randomUUID();
    async function acknowledge() {
      if (disposed || !foreground()) return;
      try {
        await api.mutate("markHyperConversationRead", {
          path: { conversation_id: chat }, headers: { "Idempotency-Key": key },
          body: { database_epoch: epoch, token, ...(goal && { objective_id: goal }) },
        });
      } catch (error) {
        if (!disposed && (!(error instanceof ServiceError) || error.detail.retryable)) {
          retry = setTimeout(() => void acknowledge(), backoff);
          backoff = Math.min(backoff * 2, 30000);
        }
      }
    }
    void acknowledge();
    return () => { disposed = true; clearTimeout(retry); };
  }, [api, active, connected, chat, goal, epoch, token, displayed]);
}
