import { useEffect, useMemo, useState } from "react";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import {
  childContextInvocations,
  contextAgentName,
  mainContextInvocation,
} from "../../../../../packages/client-core/conversation/context-owners";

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
  const missing = useMemo(() => {
    const ids = new Set<string>();
    for (const message of messages) {
      const id = text(message.invocation_id);
      if (id && !known[id]) ids.add(id);
    }
    if (requested && !known[requested]) ids.add(requested);
    return [...ids].sort().join("|");
  }, [messages, known, requested]);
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
  return { known, failed, resolving: connected && !!missing && !failed,
    retry: () => setRetry((value) => value + 1) };
}

export function useContextOwner(
  invocations: RecordValue[],
  messages: RecordValue[],
  requested?: string,
) {
  const owners = useContextOwners(invocations, messages, requested);
  const known = useMemo(() => Object.values(owners.known), [owners.known]);
  const mainId =
    mainContextInvocation(invocations) || mainContextInvocation(known);
  const selected = requested === mainId ? "" : requested || "";
  return { ...owners, known, mainId, selected, displayId: selected || mainId };
}

export type ContextOwnerState = ReturnType<typeof useContextOwner>;

export function ContextOwnerLabel({
  invocations,
  selected,
  mainId,
  label = "Context owner",
}: {
  invocations: RecordValue[];
  selected: string;
  mainId: string;
  label?: string;
}) {
  const t = useTranslation();
  const owner = invocations.find((item) => item.id === (selected || mainId));
  const name = owner
    ? contextAgentName(owner)
    : selected
      ? t("Selected Agent")
      : "";
  const siblings = childContextInvocations(invocations).filter(
    (item) => contextAgentName(item) === name,
  );
  const ordinal = siblings.findIndex((item) => item.id === selected) + 1;
  const ownerLabel = selected && ordinal > 0 ? `${name} · ${ordinal}` : name;
  const kind = t(selected ? "Subagent" : "Main Agent");
  const tooltip = [kind, ownerLabel, owner ? t(text(owner.status)) : selected]
    .filter(Boolean)
    .join(" · ");
  return (
    <div
      className="context-owner-label"
      role="group"
      aria-label={t(label)}
      data-tooltip={tooltip}
      aria-describedby="zeek-tooltip"
    >
      <Glyph name={selected ? "cpu" : "chat"} size={14} />
      <span className="context-owner-kind">{kind}</span>
      {!!ownerLabel && (
        <>
          <span aria-hidden="true">·</span>
          <strong className="context-owner-name" data-no-i18n>
            {ownerLabel}
          </strong>
        </>
      )}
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
