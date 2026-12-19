import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { useMemo, type KeyboardEvent } from "react";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import {
  categoryTabId,
  findSettingsCategories,
  settingsIcons,
  settingsPanelId,
  settingsSearchId,
  type SettingsCategory,
} from "./settings-navigation";
import "./settings-navigation.css";
import {
  SettingsScope,
  userSettingsTarget,
  type SettingsTarget,
} from "./SettingsScope";

export function SettingsNavigation({
  category,
  onSelect,
  query,
  onQueryChange,
  target = userSettingsTarget,
  onTargetChange,
  preferredWorkspace,
  scopeLocked = false,
}: {
  category: SettingsCategory;
  onSelect: (category: SettingsCategory) => void;
  query: string;
  onQueryChange: (query: string) => void;
  target?: SettingsTarget;
  onTargetChange?: (target: SettingsTarget) => void;
  preferredWorkspace?: string;
  scopeLocked?: boolean;
}) {
  const t = useTranslation();
  const results = useMemo(() => findSettingsCategories(query), [query]);
  const keyboardSelect = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    const next =
      event.key === "ArrowDown"
        ? (index + 1) % results.length
        : event.key === "ArrowUp"
          ? (index + results.length - 1) % results.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? results.length - 1
              : -1;
    if (next < 0) return;
    event.preventDefault();
    onSelect(results[next].category);
    document.getElementById(categoryTabId(results[next].category))?.focus();
  };
  return (
    <Localized>
      <div className="settings-navigation">
        {onTargetChange && (
          <SettingsScope
            target={target}
            onChange={onTargetChange}
            preferredWorkspace={preferredWorkspace}
            locked={scopeLocked}
          />
        )}
        <div className="settings-search">
          <Glyph name="search" size={16} />
          <input
            id={settingsSearchId}
            type="search"
            aria-label="Search settings"
            placeholder="Search settings…"
            autoComplete="off"
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape" && query) {
                event.stopPropagation();
                onQueryChange("");
              }
              if (event.key === "Enter" && results[0]) {
                event.preventDefault();
                onSelect(results[0].category);
              }
            }}
          />
          {query && (
            <IconButton
              icon="close"
              label="Clear settings search"
              onClick={() => {
                onQueryChange("");
                document.getElementById(settingsSearchId)?.focus();
              }}
            />
          )}
        </div>
        <nav
          className="settings-category-list"
          ref={bindTabIndicator}
          role="tablist"
          aria-label="Settings categories"
          aria-orientation="vertical"
        >
          {results.map(({ category: item, detail }, index) => (
            <button
              key={item}
              id={categoryTabId(item)}
              type="button"
              role="tab"
              aria-label={item}
              aria-selected={category === item}
              aria-controls={settingsPanelId}
              tabIndex={
                category === item ||
                (!results.some((row) => row.category === category) &&
                  index === 0)
                  ? 0
                  : -1
              }
              className={`settings-category ${category === item ? "selected" : ""}`}
              onClick={() => onSelect(item)}
              onKeyDown={(event) => keyboardSelect(event, index)}
            >
              <Glyph name={settingsIcons[item]} size={18} />
              <span>
                <strong>{item}</strong>
                {detail && <small data-no-i18n>{t(detail)}</small>}
              </span>
            </button>
          ))}
          {!results.length && (
            <p className="settings-search-empty" role="status">
              No matching settings. Try another keyword.
            </p>
          )}
        </nav>
      </div>
    </Localized>
  );
}
