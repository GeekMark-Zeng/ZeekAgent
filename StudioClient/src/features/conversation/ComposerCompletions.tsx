import { useLayoutEffect, useRef } from "react";
import { Localized, useTranslation } from "../../i18n";
import { Glyph } from "../../ui";
import type { useComposerCompletions } from "./use-composer-completions";
import "./composer-completions.css";

export function ComposerCompletions({
  completion,
}: {
  completion: ReturnType<typeof useComposerCompletions>;
}) {
  const active = useRef<HTMLButtonElement>(null);
  const t = useTranslation();
  useLayoutEffect(() => {
    if (completion.open) active.current?.scrollIntoView?.({ block: "nearest" });
  }, [completion.activeId, completion.open]);
  if (!completion.open) return null;
  return (
    <Localized>
      <div className="autocomplete">
        <div
          role="listbox"
          id={completion.listId}
          aria-label="Input suggestions"
          className="autocomplete-listbox"
        >
          {completion.groups.map((group) => (
            <div
              key={group.kind}
              role="group"
              aria-label={t(group.title)}
              className="autocomplete-group"
            >
              <div className="autocomplete-heading" aria-hidden="true">
                {group.title}
              </div>
              <div className="autocomplete-options">
                {group.rows.map((item) => (
                  <button
                    type="button"
                    role="option"
                    key={item.key}
                    id={completion.optionId(item)}
                    tabIndex={-1}
                    ref={item.key === completion.activeKey ? active : undefined}
                    aria-selected={item.key === completion.activeKey}
                    aria-disabled={!item.available}
                    disabled={!item.available}
                    onMouseDown={(event) => event.preventDefault()}
                    onMouseMove={() => completion.highlight(item)}
                    onClick={() => completion.select(item)}
                  >
                    <Glyph
                      name={
                        item.kind === "skill"
                          ? "book"
                          : item.kind === "agent"
                            ? "users"
                            : "terminal"
                      }
                    />
                    <span className="autocomplete-copy">
                      <strong translate="no">{`${item.kind === "agent" ? "@" : item.kind === "command" ? "/" : ""}${item.name}`}</strong>
                      {item.kind === "skill" && (
                        <span className="autocomplete-source" translate="no">
                          {item.reference}
                        </span>
                      )}
                      {!!item.description && (
                        <small data-no-i18n={item.kind !== "command"}>
                          {item.description}
                        </small>
                      )}
                    </span>
                  </button>
                ))}
                {(group.loading || group.error || !group.rows.length) && (
                  <p className="autocomplete-status" role="status">
                    {group.error
                      ? group.kind === "skill"
                        ? "Unable to load skills."
                        : "Unable to load suggestions."
                      : group.loading
                        ? "Loading…"
                        : "No matches."}
                  </p>
                )}
              </div>
            </div>
          ))}
        </div>
        <div className="autocomplete-help" aria-hidden="true">
          <kbd>↑</kbd>
          <kbd>↓</kbd> Navigate <kbd>Enter</kbd> Choose <kbd>Esc</kbd> Close
        </div>
      </div>
    </Localized>
  );
}
