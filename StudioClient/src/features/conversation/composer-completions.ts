import { record, text, type RecordValue } from "../../state/records";

export type CompletionKind = "command" | "skill" | "agent";
export interface ComposerCompletion {
  key: string;
  kind: CompletionKind;
  name: string;
  description: string;
  reference: string;
  available: boolean;
}

export function completionToken(draft: string) {
  const slash = draft.match(/^\/(\S*)$/);
  if (slash) return { kind: "slash" as const, query: slash[1] };
  const mention = draft.match(/(?:^|\s)@([\w-]*)$/);
  return mention ? { kind: "mention" as const, query: mention[1] } : null;
}

export function catalogCompletion(
  item: RecordValue,
  kind: CompletionKind,
): ComposerCompletion {
  return {
    key: `${kind}:${text(item.id)}`,
    kind,
    name: text(item.name),
    description: text(item.description),
    reference:
      kind === "skill"
        ? text(item.qualified_name) || text(item.id)
        : text(item.name),
    available: item.available === true,
  };
}

export function skillCompletion(item: RecordValue): ComposerCompletion {
  const definition = record(item.definition);
  return {
    key: `skill:${text(item.id)}`,
    kind: "skill",
    name: text(definition.name),
    description: text(definition.description),
    reference: text(record(item.source).qualified_name) || text(item.id),
    available: item.enabled === true,
  };
}

export function matchesCompletion(item: ComposerCompletion, query: string) {
  return `${item.name} ${item.reference} ${item.description}`
    .toLowerCase()
    .includes(query.toLowerCase());
}

export function completionValue(
  item: ComposerCompletion,
  draft: string,
  skillTemplate: string,
) {
  if (item.kind === "command") return `/${item.name} `;
  if (item.kind === "agent") return draft.replace(/@[\w-]*$/, `@${item.name} `);
  return `${skillTemplate.replace("{skill}", `\`${item.reference}\``)} `;
}
