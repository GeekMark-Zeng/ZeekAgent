import { useEffect, useMemo, useState } from "react";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../state/records";
import { useTranslation } from "../../i18n";
import { Badge, Button } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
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

export function ContextOwnerPicker({
  invocations,
  selected,
  mainId,
  onChange,
}: {
  invocations: RecordValue[];
  selected: string;
  mainId: string;
  onChange: (id: string) => void;
}) {
  const t = useTranslation();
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
      description,
      group: t("Subagents"),
      icon: "cpu" as const,
    };
  });
  if (selected && !options.some((option) => option.value === selected))
    options.push({
      value: selected,
      label: t("Selected Agent"),
      description: selected,
      group: t("Subagents"),
      icon: "cpu",
    });
  const owner = invocations.find((item) => item.id === (selected || mainId));
  return (
    <section className="context-owner-picker" aria-label={t("Context owner")}>
      <div className="context-owner-heading">
        <strong>{t("Context owner")}</strong>
        <Badge>{selected ? t("Subagent") : t("Main Agent")}</Badge>
      </div>
      <MenuSelect
        label="Context owner"
        icon="cpu"
        value={selected}
        onChange={onChange}
        panelWidth="trigger"
        searchLabel="Search Agents"
        align="start"
        options={[
          {
            value: "",
            label: t("Main Agent"),
            description: t("Latest model request from the main Agent"),
            icon: "chat",
            group: t("Conversation"),
          },
          ...options,
        ]}
      />
      <div className="context-owner-meta">
        {!!owner?.agent_ref && (
          <span className="context-owner-name" data-no-i18n>
            {contextAgentName(owner)}
          </span>
        )}
        {!!owner?.status && (
          <span className="context-owner-status">
            <span
              aria-hidden="true"
              className={
                owner.status === "running"
                  ? "agent-spinner"
                  : "context-owner-dot"
              }
            />
            {t(text(owner.status))}
          </span>
        )}
        <span>{t("Selection stays unchanged when other Agents run.")}</span>
      </div>
    </section>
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
