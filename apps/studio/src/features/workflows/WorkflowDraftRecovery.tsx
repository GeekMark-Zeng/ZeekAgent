import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { record, text } from "../../../../../packages/client-core/records";
import { MenuSelect, type MenuOption } from "../shared/MenuSelect";

export function workflowDraftKey(scope: string, workspace: string, id: string) {
  return "zeek-studio-workflow:" + JSON.stringify([scope, workspace, id || "draft"]);
}

export function readWorkflowDraft(key: string) {
  try {
    const data = record(JSON.parse(localStorage.getItem(key) || "null"));
    const document = record(data.document);
    if (document.schema_version === "zeek.workflow/1")
      return { document, baseVersion: typeof data.baseVersion === "number" ? data.baseVersion : undefined };
  } catch { /* Unreadable browser storage has no restorable draft. */ }
}

export function WorkflowDraftRecovery({ scope, workspace, open }: {
  scope: string; workspace: string; open: (id: string) => void;
}) {
  const t = useTranslation();
  const { notice } = useClient();
  const prefix = `zeek-studio-workflow:${workspace}:`;
  const [keys] = useState(() => {
    try { return Object.keys(localStorage).filter(key => key.startsWith(prefix) && !key.endsWith(":run")); }
    catch { return []; }
  });
  const [options, setOptions] = useState<MenuOption[]>([]);
  if (!keys.length) return null;
  return <MenuSelect icon="history" label="Recover older local drafts" value="" options={options}
    onOpen={() => setOptions(keys.flatMap(key => {
      const draft = readWorkflowDraft(key);
      return draft ? [{ value: key, label: text(record(draft.document.display).name, t("Untitled workflow")),
        description: key.slice(prefix.length) }] : [];
    }))}
    footer={<span>{t("Choose an older draft to copy its document into a new local draft for this service.")}
      {" "}<code data-no-i18n>{scope}</code></span>}
    onChange={key => {
      const draft = readWorkflowDraft(key);
      if (!draft) return;
      const id = `new:recovered:${key.slice(prefix.length)}`;
      try {
        const destination = workflowDraftKey(scope, workspace, id);
        if (!readWorkflowDraft(destination))
          localStorage.setItem(destination, JSON.stringify({ document: draft.document }));
        open(id);
      } catch (error) { notice(error instanceof Error ? error.message : String(error)); }
    }}
  />;
}
