import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ConversationSource } from "../../state/client-context";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { useTranslation } from "../../i18n";
import { MessageView } from "./MessageView";

export type TranscriptSource = Exclude<
  ConversationSource,
  { kind: "checkpoint" | "delivery_file" | "browser_execution" | "browser_report" | "operation" }
> & { sessionId: string };
type MessageSource = Extract<TranscriptSource, { kind: "message" }>;

function focusSource(node: HTMLElement) {
  node.focus({ preventScroll: true });
  node.scrollIntoView?.({ block: "center" });
}

function ArchivedReply({ source }: { source: MessageSource }) {
  const t = useTranslation();
  const { api } = useClient();
  const options = { path: { message_id: source.id } };
  const reply = useQuery("getMessage", options);
  useEffect(() => () => api.evict("getMessage", options), [api, source.id]);
  const panel = useRef<HTMLDivElement>(null);
  const current = reply.row;
  const matches =
    current.id === source.id &&
    current.session_id === source.sessionId &&
    current.role === (source.role || "assistant") &&
    current.status === "completed" &&
    current.version === source.version &&
    current.content_digest === source.digest;
  useLayoutEffect(() => {
    if ((matches || reply.error || reply.loaded) && panel.current)
      focusSource(panel.current);
  }, [matches, reply.error, reply.loaded]);
  return (
    <div
      ref={panel}
      className="conversation-reference"
      data-reference-preview
      tabIndex={-1}
    >
      {reply.error || (reply.loaded && !matches) ? (
        <p role="status">
          {t(source.role === "coordinator"
            ? "The referenced instruction is no longer available at this version."
            : "The referenced reply is no longer available at this version.")}
        </p>
      ) : matches ? (
        <>
          <strong>{t(source.role === "coordinator" ? "Referenced instruction" : "Referenced reply")}</strong>
          <MessageView message={current} hideTools />
        </>
      ) : (
        <p role="status">{t("Loading…")}</p>
      )}
    </div>
  );
}

export function ConversationReference({
  source,
  ready,
  area,
  revision,
  jumpToMessage,
}: {
  source: TranscriptSource;
  ready: boolean;
  area: HTMLElement | null;
  revision: number;
  jumpToMessage: (id: string) => void;
}) {
  const t = useTranslation();
  const [missing, setMissing] = useState(false);
  const handled = useRef(false);
  const [timelineRevision, setTimelineRevision] = useState(0);
  useLayoutEffect(() => {
    if (!area || !ready || handled.current) return;
    const kind = source.kind;
    // A snapshot can arrive before the timeline has resolved its earlier runs.
    // Only fall back to a separate preview after the transcript has mounted.
    if (kind === "message" && area.querySelector('.conversation-loading[role="status"]')) {
      const observer = new MutationObserver(() => {
        if (!area.querySelector('.conversation-loading[role="status"]')) {
          observer.disconnect();
          setTimelineRevision(value => value + 1);
        }
      });
      observer.observe(area, { childList: true, subtree: true, attributeFilter: ["role"] });
      return () => observer.disconnect();
    }
    const nodes = area.querySelectorAll<HTMLElement>(`[data-${kind}-id]`);
    const target = [...nodes].find((node) => {
      if (
        node.closest("[data-reference-preview]") ||
        node.closest("[hidden]") ||
        node.getAttribute(`data-${kind}-id`) !== source.id
      )
        return false;
      return source.kind === "message"
        ? (!source.role || node.dataset.messageRole === source.role) &&
            node.dataset.messageDigest === source.digest &&
            Number(node.dataset.messageVersion) === source.version
        : node.dataset.sourceRun === source.runId &&
            Number(node.dataset.sourceGeneration) === source.generation &&
            Number(node.dataset.sourceVersion) === source.version;
    });
    if (target) {
      handled.current = true;
      setMissing(false);
      if (kind === "message") {
        // A paired coordinator receipt is anchored in its forwarded input's footer.
        jumpToMessage(target.closest<HTMLElement>(".message")?.dataset.messageId || source.id);
        target.focus({ preventScroll: true });
      } else focusSource(target);
    } else setMissing(true);
  }, [area, ready, revision, source, jumpToMessage, timelineRevision]);
  if (!missing) return null;
  if (source.kind === "message") return <ArchivedReply source={source} />;
  return (
    <p role="status" className="conversation-reference">
      {t("This decision is no longer pending at this version.")}
    </p>
  );
}
