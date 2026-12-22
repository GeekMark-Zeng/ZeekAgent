import {
  createContext,
  useContext,
  useMemo,
  useRef,
  useState,
  type InputHTMLAttributes,
  type ReactNode,
  type RefObject,
} from "react";
import { nameOf, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { useQuery } from "../../state/queries";
import { catalogModelRef } from "../../../../../packages/client-core/providers/model-profiles";
import { IconButton } from "../../../../../packages/design-system/ui";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { LoadMore } from "./LoadMore";
import { MenuSelect, type MenuOption } from "./MenuSelect";

export const ResourceInputs = createContext<{
  workspaceId?: string;
  agentType?: string;
  workspaceChoice?: boolean;
  showErrors?: boolean;
  chooseRoot?: () => void;
  importActions?: ReactNode;
} | null>(null);

type InputProps = InputHTMLAttributes<HTMLInputElement>;

const references = {
  builtin_name: ["listAgents", "Choose a built-in agent", "Search agents"],
  workspace_id: ["listWorkspaces", "Choose workspace", "Search workspaces"],
  model_ref: ["listProviders", "Configured models", "Search models"],
  template_refs: ["listAgents", "Choose a subagent", "Search agents"],
  tools: ["listAgents", "Tools in use", "Search tools"],
  skills: ["listSkills", "Choose a skill", "Search skills"],
} as const;
export type ReferenceField = keyof typeof references;

function suggestions(field: ReferenceField, rows: RecordValue[], agentType?: string): MenuOption[] {
  if (field === "builtin_name")
    return rows
      .filter((row) => record(row.source).scope === "builtin" && record(row.definition).type === "main")
      .map((row) => {
        const definition = record(row.definition);
        return {
          value: text(definition.name),
          label: text(definition.name),
          description: text(definition.description),
        };
      });
  if (field === "workspace_id")
    return rows
      .filter((row) => !row.archived && !row.deleted_at)
      .map((row) => ({
        value: text(row.id),
        label: nameOf(row),
        description: text(row.root_path),
      }));
  const enabled = rows.filter((row) => row.enabled !== false);
  if (field === "model_ref")
    return enabled.flatMap((row) =>
      records(record(row.definition).model_profiles).map((model) => ({
        value: String(row.id) + "/" + text(model.name),
        label: text(model.name),
        description: nameOf(row),
      })),
    );
  if (field === "tools") {
    const names = new Set<string>();
    for (const row of enabled) {
      if (record(row.definition).type !== agentType || !Array.isArray(row.effective_tools)) continue;
      for (const name of row.effective_tools)
        if (typeof name === "string" && name && !name.includes("*")) names.add(name);
    }
    return [...names].sort().map((name) => ({ label: name, value: name }));
  }
  return enabled
    .filter((row) => field === "skills" || record(row.definition).type === "sub")
    .map((row) => ({
      value: text(record(row.source).qualified_name) || text(row.id),
      label: nameOf(row),
      description: text(record(row.source).qualified_name) || text(record(row.definition).description),
    }));
}

export function ReferenceMenu({
  field,
  value,
  choose,
  entries,
  anchor,
}: {
  field: ReferenceField;
  value: string;
  choose: (value: string) => void;
  entries?: string[];
  anchor: RefObject<HTMLElement | null>;
}) {
  const context = useContext(ResourceInputs);
  const [operation, label, searchLabel] = references[field];
  const workspaceId = field === "workspace_id" ? "" : context?.workspaceId || "";
  const [requested, setRequested] = useState<string>();
  const scope = workspaceId ? { query: { workspace_id: workspaceId } } : {};
  const source = useQuery(operation, scope, requested === workspaceId);
  const options = useMemo(() => {
    if (requested !== workspaceId) return [];
    const all = suggestions(field, source.rows, context?.agentType);
    return entries ? all.filter((option) => !entries.includes(option.value) || option.value === value) : all;
  }, [field, source.rows, context?.agentType, entries, value, requested, workspaceId]);
  return (
    <MenuSelect
      label={label}
      icon="caret"
      searchLabel={searchLabel}
      className={entries ? "dock-icon-menu reference-list-menu" : "dock-icon-menu model-reference-menu"}
      anchorRef={anchor}
      panelWidth="trigger"
      renderInWindow
      options={options}
      value={field === "model_ref" ? catalogModelRef(source.rows, value) : value}
      onOpen={() => setRequested(workspaceId)}
      busy={source.loading}
      onChange={choose}
      hint={
        source.error
          ? "Unable to load options. You can enter a value manually."
          : field === "tools"
            ? "From enabled agents of the same type. You can also type a name."
            : undefined
      }
      footer={
        source.row.next_cursor ? (
          <LoadMore operation={operation} options={scope} data={source.data} />
        ) : undefined
      }
    />
  );
}

export function ResourceInput({
  field,
  choose,
  ...input
}: InputProps & {
  field: string;
  choose: (value: string) => void;
}) {
  const context = useContext(ResourceInputs);
  const t = useTranslation();
  const anchor = useRef<HTMLDivElement>(null);
  if (context?.chooseRoot && field === "root_path")
    return (
      <div className="schema-folder">
        <input {...input} />
        <IconButton
          icon="folderOpen"
          type="button"
          label={t("Choose directory")}
          onClick={context.chooseRoot}
        />
      </div>
    );
  if (
    context &&
    (field === "model_ref" ||
      field === "builtin_name" ||
      (field === "workspace_id" && context.workspaceChoice))
  )
    return (
      <div ref={anchor} className="model-reference-input">
        <input {...input} />
        <ReferenceMenu anchor={anchor} field={field} value={text(input.value)} choose={choose} />
      </div>
    );
  return <input {...input} />;
}
