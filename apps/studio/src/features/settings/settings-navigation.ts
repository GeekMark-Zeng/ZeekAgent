import { studioPalettes } from "../../../../../packages/client-core/settings/preferences-model";
import { translate } from "../../../../../packages/design-system/i18n";
import type { IconName } from "../../../../../packages/design-system/ui";
import { serviceSections } from "./service-settings-sections";

export const settingsCategories = [
  "General",
  "Appearance",
  "Workspace",
  "Archived sessions",
  "Providers & models",
  "Model assignments",
  "Memory",
  "Permissions",
  "Execution",
  "Retention",
  "Data & recovery",
] as const;
export type SettingsCategory = (typeof settingsCategories)[number];
export const settingsSearchId = "settings-search";
export const settingsPanelId = "settings-panel";
export const categoryTabId = (category: SettingsCategory) =>
  `settings-${category.toLowerCase().replace(/[^a-z]+/g, "-")}`;

export const settingsIcons: Record<SettingsCategory, IconName> = {
  General: "settings",
  Appearance: "palette",
  Workspace: "folder",
  "Archived sessions": "archive",
  "Providers & models": "plug",
  "Model assignments": "cpu",
  Memory: "brain",
  Permissions: "shield",
  Execution: "activity",
  Retention: "history",
  "Data & recovery": "database",
};

// Search presentation metadata only. Provider credentials and live setting values are never indexed.
const pageTerms: Partial<Record<SettingsCategory, string[]>> = {
  Appearance: [
    "Color theme",
    "Display mode",
    "Dark themes",
    "Light themes",
    ...Object.values(studioPalettes),
    "Follow system",
    "Dark",
    "Light",
    "Language & typography",
    "Interface language",
    "UI font",
    "UI text size",
    "Adjust all interface text continuously. Changes apply immediately.",
    "Code font",
    "Code preview",
    "Syntax highlighting",
  ],
  General: [
    "Local service",
    "CoreService connection",
    "Manage connection",
    "Factory reset",
    "Review reset",
  ],
  Workspace: [
    "Workspaces",
    "Open folder",
    "Workspace defaults",
    "Execution environment",
    "Model preference",
    "Edit workspace configuration",
    "Context and memory",
    "Memory retrieval",
    "Automatic extraction",
    "Configuration sources",
  ],
  "Archived sessions": [
    "Archived conversations",
    "Restore session",
    "Delete session",
  ],
  "Providers & models": [
    "Providers",
    "Models",
    "Credential reference",
    "API key",
    "Base URL",
    "Model ID",
    "Protocol",
    "Integration type",
    "SDK runtime reference",
    "Discovered models",
    "Temperature",
    "Context window",
    "Maximum output tokens",
    "Thinking effort",
  ],
  "Model assignments": [
    "Default session model",
    "Intent classification model",
    "Summary model",
    "Understand requests",
    "Summarize sessions",
  ],
  Memory: [
    "Long-term memory",
    "Learn from sessions",
    "Automatic extraction",
    "Memory extraction model",
    "Recall relevant knowledge",
    "Memory retrieval",
    "Embedding provider",
    "Keyword search only",
    "Maximum results",
  ],
  Permissions: [
    "Session permissions",
    "Read only",
    "Workspace access",
    "Full access",
    "Set permissions in the session composer. Each session has its own choice, which applies immediately to subsequent tool calls.",
  ],
  "Data & recovery": [
    "Recovery & diagnostics",
    "Complete service configuration",
  ],
};
const normalized = (value: string) =>
  value.normalize("NFKC").trim().toLowerCase();
const searchText = (terms: readonly string[]) =>
  normalized(
    terms.flatMap((term) => [term, translate(term, "zh-CN")]).join(" "),
  );

export function matchesSettingsQuery(query: string, terms: readonly string[]) {
  const words = normalized(query).split(/\s+/).filter(Boolean);
  const text = searchText(terms);
  return words.length > 0 && words.every((word) => text.includes(word));
}

function categoryTerms(category: SettingsCategory) {
  return [
    category,
    ...(pageTerms[category] ?? []),
    ...(serviceSections[category] ?? []).flatMap((section) => [
      section.title,
      section.description,
      section.advancedTitle ?? "",
      ...[...(section.fields ?? []), ...(section.advanced ?? [])].flatMap(
        (field) => [
          field.label,
          field.hint ?? "",
          field.path,
          ...(field.choices?.map(([, label]) => label) ?? []),
        ],
      ),
    ]),
  ];
}

export function findSettingsCategories(query: string) {
  return settingsCategories.flatMap((category) => {
    if (!query.trim()) return [{ category, detail: "" }];
    const terms = categoryTerms(category);
    if (!matchesSettingsQuery(query, terms)) return [];
    return [
      {
        category,
        detail:
          terms.slice(1).find((term) => matchesSettingsQuery(query, [term])) ??
          "",
      },
    ];
  });
}
