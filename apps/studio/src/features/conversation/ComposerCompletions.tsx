import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { createPortal } from "react-dom";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";
import type { useComposerCompletions } from "./use-composer-completions";
import "./composer-completions.css";
import { useMenuSurface } from "../shared/use-menu-surface";

export function ComposerCompletions({
  completion,
  anchor,
}: {
  completion: ReturnType<typeof useComposerCompletions>;
  anchor: RefObject<HTMLTextAreaElement | null>;
}) {
  const active = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const t = useTranslation();
  const surface = useMenuSurface({
    open: completion.open,
    anchor,
    panel,
    width: 420,
    focusable: false,
    onClose: completion.dismiss,
  });
  useEffect(() => {
    if (!completion.open || !surface.ready) return;
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (
        target?.nodeType &&
        !panel.current?.contains(target) &&
        target !== anchor.current
      )
        completion.dismiss();
    };
    document.addEventListener("pointerdown", outside, true);
    return () => document.removeEventListener("pointerdown", outside, true);
  }, [completion.open, surface.ready, completion.dismiss, anchor]);
  useLayoutEffect(() => {
    if (completion.open) active.current?.scrollIntoView?.({ block: "nearest" });
  }, [completion.activeId, completion.open, surface.ready, surface.target]);
  if (!completion.open) return null;
  const suffix = surface.native ? "-visual" : "";
  return (
    <>
      {surface.native && (
        <div
          className="autocomplete-accessible"
          role="listbox"
          id={completion.listId}
          aria-label={t("Input suggestions")}
        >
          {completion.groups
            .flatMap((group) => group.rows)
            .map((item) => (
              <div
                key={item.key}
                role="option"
                id={completion.optionId(item)}
                aria-selected={item.key === completion.activeKey}
                aria-disabled={!item.available}
              >
                {item.name}
              </div>
            ))}
        </div>
      )}
      {createPortal(
        <Localized>
          <div
            ref={panel}
            className="autocomplete"
            style={{
              ...surface.style,
              position: "fixed",
              bottom: "auto",
              right: "auto",
            }}
          >
            <div
              role="listbox"
              id={`${completion.listId}${suffix}`}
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
                        id={`${completion.optionId(item)}${suffix}`}
                        tabIndex={-1}
                        ref={
                          item.key === completion.activeKey ? active : undefined
                        }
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
                            <span
                              className="autocomplete-source"
                              translate="no"
                            >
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
        </Localized>,
        surface.target,
      )}
    </>
  );
}
