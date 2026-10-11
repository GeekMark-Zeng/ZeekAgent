import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../state/records";
import { useTranslation } from "../../i18n";
import { Button, Glyph } from "../../ui";
import { childContextInvocations, contextAgentName } from "./context-owners";

export function useContextOwners(
  invocations: RecordValue[],
  messages: RecordValue[],
  requested?: string,
) {
  const { api, connected } = useClient();
  const [resolved, setResolved] = useState<Record<string, RecordValue>>({});
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const known = useMemo(() => {
    const result = { ...resolved };
    for (const item of invocations) {
      const id = text(item.id);
      if (!result[id] || number(item.version) >= number(result[id].version))
        result[id] = item;
    }
    return result;
  }, [invocations, resolved]);
  const missing = [
    ...new Set([
      ...messages.map((item) => text(item.invocation_id)),
      requested || "",
    ]),
  ]
    .filter((id) => id && !known[id])
    .sort()
    .join("|");
  useEffect(() => {
    if (!missing) {
      setFailed(false);
      return;
    }
    if (!connected) return;
    let disposed = false;
    setFailed(false);
    void Promise.allSettled(
      missing.split("|").map(
        async (id) =>
          [
            id,
            record(
              await api.read("getInvocation", {
                path: { invocation_id: id },
              }),
            ),
          ] as const,
      ),
    ).then((results) => {
      if (disposed) return;
      setResolved((previous) => ({
        ...previous,
        ...Object.fromEntries(
          results.flatMap((result) =>
            result.status === "fulfilled" ? [result.value] : [],
          ),
        ),
      }));
      setFailed(results.some((result) => result.status === "rejected"));
    });
    return () => {
      disposed = true;
    };
  }, [api, connected, missing, retry]);
  return { known, failed, retry: () => setRetry((value) => value + 1) };
}

export function contextOwnerTabId(panelId: string, value: string) {
  return `${panelId}-${value ? `child-${encodeURIComponent(value)}` : "main"}`;
}

export function ContextOwnerPicker({
  invocations,
  selected,
  mainId,
  onChange,
  panelId,
}: {
  invocations: RecordValue[];
  selected: string;
  mainId: string;
  onChange: (id: string) => void;
  panelId: string;
}) {
  const t = useTranslation();
  const list = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const children = childContextInvocations(invocations);
  const counts = new Map<string, number>();
  const options = children.map((item) => {
    const name = contextAgentName(item);
    const ordinal = (counts.get(name) || 0) + 1;
    counts.set(name, ordinal);
    const capturedAt = text(item.created_at);
    const date = new Date(capturedAt);
    const description = [
      t("Subagent"),
      t(text(item.status)),
      Number.isNaN(date.valueOf()) ? "" : date.toLocaleString(),
    ]
      .filter(Boolean)
      .join(" · ");
    return {
      value: text(item.id),
      label: `${name} · ${ordinal}`,
      name,
      ordinal,
      status: text(item.status),
      description,
    };
  });
  if (selected && !options.some((option) => option.value === selected))
    options.push({
      value: selected,
      label: t("Selected Agent"),
      name: t("Selected Agent"),
      ordinal: 0,
      status: "",
      description: selected,
    });
  const main = invocations.find((item) => item.id === mainId);
  const root = {
    value: "",
    label: t("Main Agent"),
    name: t("Main Agent"),
    ordinal: 0,
    status: text(main?.status),
    description: [
      main?.agent_ref && contextAgentName(main),
      main?.status && t(text(main.status)),
    ]
      .filter(Boolean)
      .join(" · "),
  };
  const choices = [root, ...options];
  const labels = options.map((item) => item.label).join("|");
  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element) return;
    const reveal = () => {
      const active = element.querySelector<HTMLElement>(
        '[aria-selected="true"]',
      );
      if (!active) return;
      const viewport = element.getBoundingClientRect();
      const bounds = active.getBoundingClientRect();
      // Move only the horizontal strip; never alter the inspector's reading position.
      if (bounds.left < viewport.left)
        element.scrollLeft += bounds.left - viewport.left;
      else if (bounds.right > viewport.right)
        element.scrollLeft += bounds.right - viewport.right;
    };
    reveal();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(reveal);
    observer.observe(element);
    return () => observer.disconnect();
  }, [selected, labels]);
  const navigate = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? choices.length - 1
          : (index + (event.key === "ArrowRight" ? 1 : -1) + choices.length) %
            choices.length;
    onChange(choices[next].value);
    list.current
      ?.querySelectorAll<HTMLButtonElement>('[role="tab"]')
      [next]?.focus({ preventScroll: true });
  };
  const tab = (item: typeof root, index: number) => (
    <button
      key={item.value}
      type="button"
      role="tab"
      id={contextOwnerTabId(panelId, item.value)}
      aria-controls={panelId}
      aria-selected={selected === item.value}
      aria-label={item.label}
      aria-description={item.description || undefined}
      tabIndex={selected === item.value ? 0 : -1}
      className="context-owner-tab"
      data-state={item.status}
      data-tooltip={[item.label, item.description].filter(Boolean).join(" · ")}
      aria-describedby="zeek-tooltip"
      onClick={() => onChange(item.value)}
      onKeyDown={(event) => navigate(event, index)}
    >
      <Glyph name={item.value ? "cpu" : "chat"} size={14} />
      <span className="context-owner-tab-name" data-no-i18n>
        {item.name}
      </span>
      {item.ordinal > 0 && (
        <span className="context-owner-tab-number" aria-hidden="true">
          {item.ordinal}
        </span>
      )}
      {!!item.status && (
        <span className="context-owner-tab-status" aria-hidden="true">
          {item.status === "running" ? (
            <span className="agent-spinner" />
          ) : (
            <Glyph
              name={
                item.status === "succeeded"
                  ? "check"
                  : item.status === "failed"
                    ? "warning"
                    : item.status === "cancelled"
                      ? "stop"
                      : "clock"
              }
              size={12}
            />
          )}
        </span>
      )}
    </button>
  );
  return (
    <div
      ref={list}
      className="context-owner-tabs"
      role="tablist"
      aria-label={t("Context owner")}
      aria-orientation="horizontal"
    >
      {tab(root, 0)}
      <div className="context-owner-children" ref={scroller}>
        {options.map((item, index) => tab(item, index + 1))}
      </div>
    </div>
  );
}

export function ContextOwnerListError({ retry }: { retry: () => void }) {
  const t = useTranslation();
  return (
    <div className="context-owner-list-error">
      <span>{t("Some Agents could not be loaded.")}</span>
      <Button icon="refresh" onClick={retry}>
        {t("Retry")}
      </Button>
    </div>
  );
}
