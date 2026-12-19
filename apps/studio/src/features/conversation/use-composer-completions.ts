import { useEffect, useId, useState, type KeyboardEvent } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { isInputMethodKey } from "../shared/input-method";
import {
  catalogCompletion,
  completionToken,
  completionValue,
  matchesCompletion,
  skillCompletion,
  type ComposerCompletion,
} from "../../../../../packages/client-core/conversation/composer-completions";

interface SkillOptions {
  scope: string;
  rows: ComposerCompletion[];
  loading: boolean;
  error: boolean;
}

export function useComposerCompletions({
  draft,
  allowMentions,
  sessionId,
  workspaceId,
  onSelect,
  onSkillSelect,
}: {
  draft: string;
  allowMentions: boolean;
  sessionId: string;
  workspaceId: string;
  onSelect: (value: string) => void;
  onSkillSelect: (value: ComposerCompletion) => void;
}) {
  const { api, connected, endpoint } = useClient();
  const listId = useId();
  const [dismissed, setDismissed] = useState(false);
  const [activeKey, setActiveKey] = useState("");
  const token = completionToken(draft);
  const open = token !== null && !dismissed && (allowMentions || token.kind !== "mention");
  const scope = `${endpoint}:${sessionId}:${workspaceId}`;
  const catalog = useQuery(
    "getCatalog",
    {
      path: { kind: token?.kind === "mention" ? "agents" : "commands" },
      query: {
        ...(sessionId ? { session_id: sessionId } : {}),
        query: token?.query || "",
      },
    },
    open && (token?.kind === "mention" || token?.start === 0),
  );
  const [skills, setSkills] = useState<SkillOptions>({
    scope: "",
    rows: [],
    loading: false,
    error: false,
  });
  const loadSkills = open && token?.kind === "slash" && connected;
  useEffect(() => {
    setDismissed(false);
    setActiveKey("");
  }, [draft, scope]);
  useEffect(() => {
    if (!loadSkills) return;
    let current = true;
    setSkills({ scope, rows: [], loading: true, error: false });
    // The completion catalog omits skill bodies. A draft with a workspace has
    // no session scope yet, so use the workspace-aware resource listing there.
    const request =
      sessionId || !workspaceId
        ? api
            .list("getCatalog", {
              path: { kind: "skills" },
              query: sessionId ? { session_id: sessionId } : {},
            })
            .then((rows) =>
              rows.map((item) => catalogCompletion(item, "skill")),
            )
        : api
            .list("listSkills", { query: { workspace_id: workspaceId } })
            .then((rows) => rows.map(skillCompletion));
    void request
      .then((rows) => {
        if (current)
          setSkills({
            scope,
            rows,
            loading: false,
            error: false,
          });
      })
      .catch(() => {
        if (current)
          setSkills({ scope, rows: [], loading: false, error: true });
      });
    return () => {
      current = false;
    };
  }, [api, scope, sessionId, workspaceId, loadSkills]);
  const kind = token?.kind === "mention" ? "agent" : "command";
  const catalogRows = catalog.error
    ? []
    : catalog.rows.map((item) =>
        catalogCompletion(
          item.name === "goal" ? { ...item, available: true } : item,
          kind,
        ),
      );
  const skillRows = skills.scope === scope ? skills.rows : [];
  const groups =
    token?.kind === "mention"
      ? [
          {
            kind: "agent" as const,
            title: "Agents",
            rows: catalogRows,
            loading: catalog.loading,
            error: !!catalog.error,
          },
        ]
      : [
          {
            kind: "command" as const,
            title: "Commands",
            rows: catalogRows,
            loading: catalog.loading,
            error: !!catalog.error,
          },
          {
            kind: "skill" as const,
            title: "Skills",
            rows: skillRows.filter((item) =>
              matchesCompletion(item, token?.query || ""),
            ),
            loading: skills.scope !== scope || skills.loading,
            error: skills.scope === scope && skills.error,
          },
        ];
  const visibleGroups =
    token?.kind === "slash" && token.start > 0
      ? groups.filter((group) => group.kind === "skill")
      : groups;
  const rows = visibleGroups.flatMap((group) => group.rows);
  const selectable = rows.filter((item) => item.available);
  const active =
    selectable.find((item) => item.key === activeKey) || selectable[0];
  useEffect(() => {
    if (active) setActiveKey(active.key);
  }, [active?.key]);
  const optionId = (item: ComposerCompletion) =>
    `${listId}-${encodeURIComponent(item.key)}`;
  const select = (item: ComposerCompletion) => {
    if (!item.available) return;
    setDismissed(true);
    if (item.kind === "skill") onSkillSelect(item);
    onSelect(completionValue(item, draft));
  };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      !open ||
      isInputMethodKey(event.nativeEvent) ||
      event.shiftKey ||
      event.altKey ||
      event.ctrlKey ||
      event.metaKey
    )
      return false;
    if (!["ArrowDown", "ArrowUp", "Enter", "Escape"].includes(event.key))
      return false;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") setDismissed(true);
    else if (event.key === "Enter") {
      if (active) select(active);
    } else if (selectable.length) {
      const index = selectable.findIndex((item) => item.key === active?.key);
      const offset = event.key === "ArrowDown" ? 1 : -1;
      setActiveKey(
        selectable[(index + offset + selectable.length) % selectable.length]
          .key,
      );
    }
    return true;
  };
  return {
    open,
    listId,
    groups: visibleGroups,
    activeKey: active?.key,
    optionId,
    select,
    onKeyDown,
    activeId: open && active ? optionId(active) : undefined,
    highlight: (item: ComposerCompletion) => {
      if (item.available) setActiveKey(item.key);
    },
    dismiss: () => setDismissed(true),
    reopen: () => setDismissed(false),
  };
}
