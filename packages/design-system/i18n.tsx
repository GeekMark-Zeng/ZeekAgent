import {
  Children,
  createContext,
  useContext,
  cloneElement,
  Fragment,
  isValidElement,
  useCallback,
  type ReactElement,
  type ReactNode,
} from "react";

import core from "./locales/core.zh.json";
import settings from "./locales/settings.zh.json";
import copy from "./locales/copy.zh.json";
import studio from "./locales/studio.zh.json";
import operations from "./locales/operations.zh.json";
import fields from "./locales/fields.zh.json";
import providers from "./locales/providers.zh.json";
import context from "./locales/context.zh.json";
import lifecycle from "./locales/lifecycle.zh.json";
import agentTasks from "./locales/agent-tasks.zh.json";
import conversation from "./locales/conversation.zh.json";
import trace from "./locales/trace.zh.json";
import appearance from "./locales/appearance.zh.json";
import workspaceSettings from "./locales/workspace-settings.zh.json";
import settingsModelMemory from "./locales/settings-model-memory.zh.json";
import settingsProvidersUi from "./locales/settings-providers-ui.zh.json";
import settingsSections from "./locales/settings-sections.zh.json";
import providerScope from "./locales/provider-scope.zh.json";
import schemaFields from "./locales/schema-fields.zh.json";

const dictionary: Record<string, string> = {
  ...core,
  ...settings,
  ...copy,
  ...studio,
  ...operations,
  ...fields,
  ...providers,
  ...context,
  ...lifecycle,
  ...agentTasks,
  ...conversation,
  ...appearance,
  ...workspaceSettings,
  ...settingsModelMemory,
  ...settingsProvidersUi,
  ...settingsSections,
  ...providerScope,
  ...schemaFields,
  ...trace,
};
const patterns: [RegExp, string][] = [
  [/^(\d+) configured models$/, "{1} configured models"],
  [/^(\d+) models?$/, "{1} models"],
  [/^Edit (.+)$/, "Edit {1}"],
  [/^Remove (.+)$/, "Remove {1}"],
  [/^Enable provider (.+)$/, "Enable provider {1}"],
  [/^Enable (.+)$/, "Enable {1}"],
  [/^Configure (.+)$/, "Configure {1}"],
  [/^Search (.+)…$/, "Search {1}…"],
  [/^New (.+)$/, "New {1}"],
  [/^Version (\d+)$/, "Version {1}"],
  [
    /^(.+) saved\. Other models are unchanged\.$/,
    "{1} saved. Other models are unchanged.",
  ],
];
export const LanguageContext = createContext<"en" | "zh-CN">("zh-CN");
type Language = "en" | "zh-CN";

export function translate(text: string, language: Language): string {
  if (language === "en" || !text.trim()) return text;
  const key = text.trim().replace(/\s+/g, " ");
  let value = dictionary[key];
  if (!value)
    for (const [pattern, template] of patterns) {
      const match = key.match(pattern);
      if (match) {
        value = dictionary[template]?.replace(
          /\{(\d+)\}/g,
          (_, index: string) =>
            dictionary[match[Number(index)]] || match[Number(index)],
        );
        break;
      }
    }
  if (!value) return text;
  return `${text.match(/^\s*/)?.[0] || ""}${value}${text.match(/\s*$/)?.[0] || ""}`;
}
export function useTranslation() {
  const language = useContext(LanguageContext);
  return useCallback(
    (text: string) => translate(text, language),
    [language],
  );
}

// Localize presentation-only React nodes. Component state, form values, code,
// and explicitly marked user content remain untouched. No DOM text is mutated.
export function localizeTree(node: ReactNode, language: Language): ReactNode {
  if (typeof node === "string") return translate(node, language);
  if (Array.isArray(node))
    return Children.map(node, (child) => localizeTree(child, language));
  if (!isValidElement(node)) return node;
  const element = node as ReactElement<Record<string, unknown>>;
  if (typeof element.type !== "string" && element.type !== Fragment)
    return node;
  const props = element.props;
  if (
    props.translate === "no" ||
    props["data-no-i18n"] ||
    ["code", "pre", "kbd", "samp", "script", "style"].includes(
      String(element.type),
    )
  )
    return node;
  const patch: Record<string, unknown> = {};
  for (const key of ["placeholder", "aria-label", "data-tooltip", "alt"])
    if (typeof props[key] === "string")
      patch[key] = translate(props[key] as string, language);
  if (typeof props.title === "string") {
    if (element.type === "button") {
      patch["data-tooltip"] = translate(props.title, language);
      patch.title = undefined;
    } else patch.title = translate(props.title, language);
  }
  if (element.type === "textarea") return cloneElement(element, patch);
  if (
    element.type === "option" &&
    props.value === undefined &&
    typeof props.children === "string"
  )
    patch.value = props.children;
  return cloneElement(
    element,
    patch,
    localizeTree(props.children as ReactNode, language),
  );
}
export function Localized({ children }: { children: ReactNode }) {
  const language = useContext(LanguageContext);
  return <>{localizeTree(children, language)}</>;
}
