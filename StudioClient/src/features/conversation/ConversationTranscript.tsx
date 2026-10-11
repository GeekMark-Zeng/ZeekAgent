import { useEffect, useMemo, useState } from "react";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../state/records";
import { useTranslation } from "../../i18n";
import { IconButton } from "../../ui";
import { MessageView } from "./MessageView";
import type { ServiceEvent } from "../../bridge/protocol";
import { ConversationTimeline } from "./ConversationTimeline";
import { createPortal } from "react-dom";
import { taskStatus } from "./AgentTasks";

function nestedInvocation(invocation: RecordValue) {
  return !!invocation.parent_id || invocation.kind === "subagent";
}

function invocationRunning(invocation: RecordValue) {
  return !["succeeded", "failed", "cancelled"].includes(
    text(invocation.status),
  );
}

function AgentStatus({
  label,
  indicator,
}: {
  label: string;
  indicator: string;
}) {
  const t = useTranslation();
  return (
    <>
      <span className={indicator} aria-hidden="true" />
      {t(label)}
    </>
  );
}

export function ConversationTranscript({
  messages,
  invocations,
  activeTools = [],
  run,
  onViewChange,
  session,
  onRun,
  tabsTarget,
  registerMainSelect,
  registerAgentSelect,
  tasks = [],
  onInspectTasks,
}: {
  messages: RecordValue[];
  invocations: RecordValue[];
  activeTools?: ServiceEvent[];
  run: RecordValue;
  onViewChange?: (invocationId: string) => void;
  session?: RecordValue;
  onRun?: (id: string) => void;
  tabsTarget?: HTMLElement | null;
  registerMainSelect?: (select: (() => void) | null) => void;
  registerAgentSelect?: (select: ((id: string) => void) | null) => void;
  tasks?: RecordValue[];
  onInspectTasks?: () => void;
}) {
  const { api, connected } = useClient();
  const t = useTranslation();
  const [resolved, setResolved] = useState<Record<string, RecordValue>>({});
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [tabs, setTabs] = useState<string[]>([]);
  const [selected, setSelected] = useState("");
  const select = (id: string) => {
    if (id === selected) return;
    // Capture the old viewport before replacing its message elements.
    onViewChange?.(id);
    setSelected(id);
  };
  useEffect(() => {
    registerMainSelect?.(() => select(""));
    return () => registerMainSelect?.(null);
  }, [registerMainSelect, selected, onViewChange]);
  const known = useMemo(() => {
    const result = { ...resolved };
    for (const item of invocations) {
      const id = text(item.id);
      if (!result[id] || number(item.version) >= number(result[id].version))
        result[id] = item;
    }
    return result;
  }, [resolved, invocations]);
  const missing = [
    ...new Set(
      [
        ...tabs,
        ...messages.map((message) => text(message.invocation_id)),
      ].filter((id) => id && !known[id]),
    ),
  ]
    .sort()
    .join("|");
  useEffect(() => {
    if (!connected || !missing) return;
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
      const found = Object.fromEntries(
        results.flatMap((result) =>
          result.status === "fulfilled" ? [result.value] : [],
        ),
      );
      setResolved((previous) => ({ ...previous, ...found }));
      setFailed(results.some((result) => result.status === "rejected"));
    });
    return () => {
      disposed = true;
    };
  }, [api, connected, missing, retry]);
  const children = Object.values(known)
    .filter(nestedInvocation)
    .sort((a, b) => text(a.created_at).localeCompare(text(b.created_at)));
  const selectedInvocation = known[selected];
  const running = (item: RecordValue) =>
    invocationRunning(item) &&
    !(
      item.run_id === run.id &&
      ["succeeded", "failed", "cancelled"].includes(text(run.status))
    );
  const state = (item: RecordValue) => {
    const task = tasks.find((candidate) => candidate.invocation_id === item.id);
    if (!task)
      return {
        label: running(item) ? "Running" : "Finished",
        indicator: running(item) ? "agent-spinner" : "agent-finished",
      };
    if (record(task.result).temporary_main)
      return { label: "Run paused", indicator: "agent-idle" };
    return {
      label: taskStatus(task),
      indicator: ["running", "cancelling"].includes(text(task.status))
        ? "agent-spinner"
        : ["blocked", "unknown"].includes(text(task.status))
          ? "agent-warning"
          : task.status === "failed"
            ? "agent-error"
            : ["queued", "cancelled"].includes(text(task.status))
              ? "agent-idle"
              : "agent-finished",
    };
  };
  const name = (item: RecordValue) =>
    text(item.agent_ref, "Agent").replace(/^builtin:/, "");
  const open = (id: string) => {
    setTabs((previous) =>
      previous.includes(id) ? previous : [...previous, id],
    );
    select(id);
  };
  useEffect(() => {
    registerAgentSelect?.(open);
    return () => registerAgentSelect?.(null);
  }, [registerAgentSelect, selected, onViewChange]);
  const visible = messages.filter((message) => {
    const id = text(message.invocation_id);
    if (selected) return id === selected;
    if (!id) return true;
    return !!known[id] && !nestedInvocation(known[id]);
  });
  const tabBar = tabs.length > 0 && (
    <div
      className="agent-tabs"
      role="tablist"
      aria-label={t("Conversation tabs")}
    >
      {!tabsTarget && (
        <button role="tab" aria-selected={!selected} onClick={() => select("")}>
          {t("Conversation")}
        </button>
      )}
      {tabs.map((id) => (
        <div className="agent-tab" key={id}>
          <button
            role="tab"
            aria-selected={selected === id}
            onClick={() => select(id)}
          >
            {known[id] && (
              <span className={state(known[id]).indicator} aria-hidden="true" />
            )}
            {name(known[id] || {})}
          </button>
          <IconButton
            icon="close"
            label={`${t("Close panel")}: ${name(known[id] || {})}`}
            onClick={() => {
              setTabs((previous) => previous.filter((value) => value !== id));
              if (selected === id) select("");
            }}
          />
        </div>
      ))}
    </div>
  );
  return (
    <div className="conversation-transcript">
      {tabsTarget ? createPortal(tabBar, tabsTarget) : tabBar}
      <div
        role="tabpanel"
        aria-label={
          selected ? name(selectedInvocation || {}) : t("Conversation")
        }
      >
        {selectedInvocation && (
          <div className="agent-output-heading">
            <AgentStatus {...state(selectedInvocation)} />
            {["failed", "cancelled"].includes(
              text(selectedInvocation.status),
            ) && (
              <span className="muted">
                {t(text(selectedInvocation.status))}
              </span>
            )}
          </div>
        )}
        {!selected && session && onRun ? (
          <ConversationTimeline
            messages={visible}
            invocations={known}
            run={run}
            session={session}
            activeTools={activeTools}
            onRun={onRun}
          />
        ) : (
          visible.map((message) => (
            <MessageView
              key={text(message.id)}
              message={message}
              activeTools={activeTools}
              hideDelegations={!selected}
            />
          ))
        )}
        {selected && !visible.length && (
          <p className="muted small">{t("Waiting for agent output…")}</p>
        )}
        {tasks.length > 0 && onInspectTasks && (
          <button
            className="link-button agent-tasks-link"
            onClick={onInspectTasks}
          >
            {t("Agent tasks")} <span data-no-i18n>({tasks.length})</span>
          </button>
        )}
        {!selected && children.length > 0 && (
          <div className="delegation-chips">
            {children.map((item) => (
              <button
                className="delegation-chip"
                key={text(item.id)}
                onClick={() => open(text(item.id))}
                aria-label={`${t("Open agent output")}: ${name(item)}`}
                data-tooltip={`${name(item)} · ${t(state(item).label)}`}
              >
                <span className={state(item).indicator} aria-hidden="true" />
                <span className="delegation-name" data-no-i18n>
                  {name(item)}
                </span>
              </button>
            ))}
          </div>
        )}
        {failed && (
          <button
            className="link-button"
            onClick={() => setRetry((value) => value + 1)}
          >
            {t("Retry loading agent messages")}
          </button>
        )}
      </div>
    </div>
  );
}
