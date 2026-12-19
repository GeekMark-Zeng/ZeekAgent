import { useContext, useEffect, useState, useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { TranscriptArea } from "./CoordinationTranscript";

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

export function useReadConversation(chat: string, goal: string, epoch: string, token: string, anchor: string) {
  const { api, connected } = useClient();
  const active = useSyncExternalStore(watchForeground, foreground);
  const area = useContext(TranscriptArea);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!area) return;
    const message = Array.from(area.querySelectorAll<HTMLElement>(".message[data-message-id]"))
      .find(node => node.dataset.messageId === anchor);
    if (!message) return;
    if (typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(entries => {
      const last = entries.at(-1);
      setVisible(!!last?.isIntersecting && last.intersectionRatio > 0);
    }, { root: area, threshold: [0, 0.001] });
    observer.observe(message);
    return () => observer.disconnect();
  }, [area, anchor]);
  useEffect(() => {
    if (!active || !connected || !chat || !token || !visible) return;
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
  }, [api, active, connected, chat, goal, epoch, token, visible]);
}
