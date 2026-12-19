import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, IconButton, type IconName } from "../../../../../packages/design-system/ui";
import { CopyTextButton } from "../shared/CopyTextButton";
import type { DiffView } from "../../../../../packages/client-core/changes/review-layout";

export const displayDefaults = {
  split: false,
  sync: true,
  wrap: false,
  numbers: true,
  highlight: true,
  ignore: false,
  spaces: false,
};
export type DisplaySettings = typeof displayDefaults;
export type ReviewTool = "find" | "line";

const storageKey = "studio-diff-layout";
export function loadDisplay(): DisplaySettings {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) ?? "{}");
    const result = { ...displayDefaults };
    for (const key of Object.keys(result) as (keyof DisplaySettings)[]) {
      // Filtering is intentionally scoped to the open document.
      if (key !== "ignore" && typeof saved[key] === "boolean") result[key] = saved[key];
    }
    return result;
  } catch {
    return displayDefaults;
  }
}

export function saveDisplay(settings: DisplaySettings) {
  const { ignore: _, ...display } = settings;
  try {
    localStorage.setItem(storageKey, JSON.stringify(display));
  } catch {
    /* Session-only settings. */
  }
}

export function ReviewToolbar({
  path,
  view,
  settings,
  toggle,
  setView,
  legacy,
  previous,
  next,
  openTool,
  count,
  current,
  expanded,
  maximize,
  busy,
  unavailable,
}: {
  path: string;
  view: DiffView;
  settings: DisplaySettings;
  toggle: (key: keyof DisplaySettings) => void;
  setView: (value: DiffView) => void;
  legacy: boolean;
  previous: () => void;
  next: () => void;
  openTool: (tool: ReviewTool) => void;
  count?: number;
  current?: number;
  expanded: boolean;
  maximize: () => void;
  busy: boolean;
  unavailable: boolean;
}) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: Event) => {
      const node = event.target as Node;
      if (!menu.current?.contains(node) && !trigger.current?.contains(node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [open]);

  const comparing = view === "diff" || view === "full";
  const layoutLabel = settings.split ? "Unified diff" : "Side by side";
  const folding = view === "diff" ? "All lines" : "Differences";
  const fold = () => setView(view === "diff" ? "full" : "diff");
  const setLayout = () => {
    if (!comparing) setView("diff");
    else toggle("split");
  };
  function action(
    icon: IconName,
    name: string,
    run: () => void,
    options: {
      pressed?: boolean;
      shortcut?: string;
      className?: string;
      disabled?: boolean;
      keepOpen?: boolean;
    } = {},
  ) {
    return (
      <button
        type="button"
        aria-pressed={options.pressed}
        disabled={options.disabled}
        className={options.className}
        onClick={() => {
          if (!options.keepOpen) setOpen(false);
          run();
        }}
      >
        <Glyph name={icon} size={16} />
        <span>{t(name)}</span>
        {options.shortcut && <kbd>{options.shortcut}</kbd>}
        {options.pressed && <Glyph name="check" size={14} />}
      </button>
    );
  }
  function option(key: keyof DisplaySettings, name: string, icon: IconName, disabled = false) {
    return action(icon, name, () => toggle(key), {
      pressed: settings[key],
      disabled,
      keepOpen: true,
      className: key === "wrap" ? "review-wrap-entry" : undefined,
    });
  }
  const noChanges = count === 0 || busy || unavailable;
  return (
    <header
      className="review-header"
      onKeyDown={(event) => {
        if (event.key === "Escape" && open) {
          event.stopPropagation();
          setOpen(false);
          trigger.current?.querySelector("button")?.focus();
        }
      }}
    >
      <span className="review-path" data-no-i18n data-tooltip={path}>
        <Glyph name="file" size={15} />
        <span dir="auto">{path}</span>
      </span>
      <div className="review-tools" role="group" aria-label={t("File view")}>
        {comparing && (
          <div className="review-navigation">
            <IconButton
              icon="up"
              label="Previous change"
              aria-keyshortcuts="Shift+F7"
              data-tooltip-description="Shift+F7"
              onClick={previous}
              disabled={noChanges}
            />
            <span className="review-position" data-no-i18n data-tooltip={t("Change blocks")}>
              {count === undefined ? "…" : current === undefined ? count : `${current + 1}/${count}`}
            </span>
            <IconButton
              icon="down"
              label="Next change"
              aria-keyshortcuts="F7"
              data-tooltip-description="F7"
              onClick={next}
              disabled={noChanges}
            />
          </div>
        )}
        <IconButton
          className="review-find-action"
          icon="search"
          label="Find in file"
          aria-keyshortcuts="Control+F"
          data-tooltip-description="Ctrl+F"
          onClick={() => openTool("find")}
        />
        {!legacy && comparing && (
          <IconButton
            className="review-fold-action"
            icon={view === "diff" ? "unfold" : "fold"}
            label={folding}
            onClick={fold}
            aria-pressed={view === "full"}
          />
        )}
        <IconButton
          icon={comparing ? (settings.split ? "rows" : "columns") : "diff"}
          label={comparing ? layoutLabel : "Show diff"}
          onClick={setLayout}
          aria-pressed={comparing && settings.split}
        />
        <IconButton
          className="review-wrap-action"
          icon="wrap"
          label="Wrap lines"
          onClick={() => toggle("wrap")}
          aria-pressed={settings.wrap}
        />
        <IconButton
          className="review-max-action"
          icon={expanded ? "restorePanel" : "fit"}
          label={expanded ? "Restore diff" : "Maximize diff"}
          onClick={maximize}
        />
        <div ref={trigger}>
          <IconButton
            icon="more"
            label="More diff options"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          />
        </div>
      </div>
      {open && (
        <div className="review-options" role="group" aria-label={t("More diff options")} ref={menu}>
          {comparing && (
            <>
              {action("up", "Previous change", previous, {
                shortcut: "Shift+F7",
                className: "review-nav-entry",
                disabled: noChanges,
              })}
              {action("down", "Next change", next, {
                shortcut: "F7",
                className: "review-nav-entry",
                disabled: noChanges,
              })}
            </>
          )}
          {action("search", "Find in file", () => openTool("find"), {
            shortcut: "Ctrl+F",
            className: "review-find-entry",
          })}
          {action("number", "Go to line", () => openTool("line"), { shortcut: "Ctrl+G" })}
          {!legacy && (
            <>
              {comparing &&
                action(view === "diff" ? "unfold" : "fold", folding, fold, {
                  className: "review-fold-entry",
                })}
              {action("fileBefore", "Before change", () => setView("before"), { pressed: view === "before" })}
              {action("fileAfter", "After change", () => setView("after"), { pressed: view === "after" })}
            </>
          )}
          <div className="review-option-rule" />
          {option("wrap", "Wrap lines", "wrap")}
          {option("numbers", "Line numbers", "number")}
          {option("spaces", "Show whitespace", "whitespace")}
          {comparing && (
            <>
              {option("highlight", "Highlight word changes", "highlight")}
              {option("ignore", "Ignore whitespace", "text", busy || unavailable)}
              {settings.split && option("sync", "Sync horizontal scrolling", "sync", settings.wrap)}
            </>
          )}
          <div className="review-option-rule" />
          <div className="review-copy-path">
            <CopyTextButton content={path} label="Copy file path" />
            <span>{t("Copy file path")}</span>
          </div>
          {action(expanded ? "restorePanel" : "fit", expanded ? "Restore diff" : "Maximize diff", maximize, {
            className: "review-max-entry",
          })}
        </div>
      )}
    </header>
  );
}
