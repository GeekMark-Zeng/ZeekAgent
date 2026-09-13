import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../i18n";
import { Glyph, type IconName } from "../../ui";

export interface MenuOption {
  value: string;
  label: string;
  description?: string;
  group?: string;
  icon?: IconName;
  disabled?: boolean;
}

export function MenuSelect({
  label,
  value,
  options,
  onChange,
  icon,
  searchLabel,
  hint,
  disabled = false,
  className = "",
  footer,
}: {
  label: string;
  value: string;
  options: MenuOption[];
  onChange: (value: string) => void;
  icon: IconName;
  searchLabel?: string;
  hint?: string;
  disabled?: boolean;
  className?: string;
  footer?: ReactNode;
}) {
  const t = useTranslation();
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [position, setPosition] = useState<{
    left: number;
    top: number;
    width: number;
    maxHeight: number;
  } | null>(null);
  const positioned = position !== null;
  const selected = options.find((option) => option.value === value);
  const filtered = useMemo(
    () =>
      options.filter((option) =>
        [option.label, option.description, option.group]
          .filter(Boolean)
          .join(" ")
          .toLocaleLowerCase()
          .includes(query.trim().toLocaleLowerCase()),
      ),
    [options, query],
  );
  const close = (restoreFocus = false) => {
    setOpen(false);
    setPosition(null);
    if (restoreFocus) trigger.current?.focus();
  };
  const show = () => {
    if (!disabled) {
      setQuery("");
      setOpen(true);
    }
  };
  const choose = (option: MenuOption) => {
    if (disabled || option.disabled) return;
    close(true);
    if (option.value !== value) onChange(option.value);
  };
  useLayoutEffect(() => {
    if (!open || !trigger.current || !panel.current) return;
    const anchor = trigger.current.getBoundingClientRect();
    const height = panel.current.getBoundingClientRect().height;
    const width = Math.min(searchLabel ? 320 : 260, window.innerWidth - 16);
    const above = Math.max(0, anchor.top - 16);
    const below = Math.max(0, window.innerHeight - anchor.bottom - 16);
    const upward = above >= Math.min(height, 240) || above >= below;
    const maxHeight = Math.min(380, upward ? above : below);
    const next = {
      width,
      maxHeight,
      left: Math.max(
        8,
        Math.min(anchor.right - width, window.innerWidth - width - 8),
      ),
      top: upward
        ? Math.max(8, anchor.top - 8 - Math.min(height, maxHeight))
        : anchor.bottom + 8,
    };
    setPosition((previous) =>
      previous &&
      Object.keys(next).every(
        (key) =>
          previous[key as keyof typeof next] === next[key as keyof typeof next],
      )
        ? previous
        : next,
    );
  }, [open, filtered, searchLabel, footer]);
  useEffect(() => {
    if (!open || !positioned) return;
    if (search.current) search.current.focus();
    else {
      const target =
        panel.current?.querySelector<HTMLElement>(
          '[role="option"][aria-selected="true"]:not(:disabled)',
        ) ||
        panel.current?.querySelector<HTMLElement>(
          '[role="option"]:not(:disabled)',
        );
      target?.focus();
      target?.scrollIntoView?.({ block: "nearest" });
    }
    const outside = (event: Event) => {
      if (
        event.target instanceof Node &&
        !panel.current?.contains(event.target) &&
        !trigger.current?.contains(event.target)
      )
        close();
    };
    const scroll = (event: Event) => {
      if (event.target instanceof Node && panel.current?.contains(event.target))
        return;
      close();
    };
    const resize = () => close();
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", resize);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("scroll", scroll, true);
      window.removeEventListener("resize", resize);
    };
  }, [open, positioned]);
  useEffect(() => {
    if (disabled && open) close();
  }, [disabled, open]);
  const keyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
      return;
    }
    const inSearch = event.target === search.current;
    const targets = [
      ...(panel.current?.querySelectorAll<HTMLButtonElement>(
        '[role="option"]:not(:disabled)',
      ) || []),
    ];
    if (
      !inSearch &&
      ["Enter", " "].includes(event.key) &&
      event.target instanceof HTMLButtonElement &&
      event.target.getAttribute("role") === "option"
    ) {
      event.preventDefault();
      event.target.click();
      return;
    }
    if (inSearch && event.key === "Enter") {
      event.preventDefault();
      targets[0]?.click();
      return;
    }
    if (
      !["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key) ||
      (inSearch && ["Home", "End"].includes(event.key))
    )
      return;
    event.preventDefault();
    if (!targets.length) return;
    const current = targets.indexOf(
      document.activeElement as HTMLButtonElement,
    );
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? targets.length - 1
          : event.key === "ArrowDown"
            ? (current + 1) % targets.length
            : (current <= 0 ? targets.length : current) - 1;
    targets[next].focus();
    targets[next].scrollIntoView?.({ block: "nearest" });
  };
  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={`menu-select-trigger ${className}`}
        disabled={disabled}
        aria-label={t(label)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? `${id}-list` : undefined}
        data-tooltip={
          open ? undefined : `${t(label)}: ${selected?.label ?? value}`
        }
        aria-describedby="zeek-tooltip"
        onClick={() => (open ? close() : show())}
        onKeyDown={(event) => {
          if (["ArrowDown", "ArrowUp"].includes(event.key)) {
            event.preventDefault();
            show();
          }
        }}
      >
        <Glyph name={selected?.icon || icon} size={14} />
        <span className="menu-select-value" data-no-i18n>
          {selected?.label || value || t(label)}
        </span>
        <Glyph name="caret" size={11} />
      </button>
      {open &&
        createPortal(
          <div
            ref={panel}
            className="menu-select-popover"
            onKeyDown={keyDown}
            style={
              position
                ? { ...position, visibility: "visible" }
                : {
                    left: 0,
                    top: 0,
                    width: Math.min(
                      searchLabel ? 320 : 260,
                      window.innerWidth - 16,
                    ),
                    maxHeight: 380,
                    visibility: "hidden",
                  }
            }
          >
            <div className="menu-select-heading">
              <span>{t(label)}</span>
              <kbd>Esc</kbd>
            </div>
            {searchLabel && (
              <div className="menu-select-search">
                <Glyph name="search" size={15} />
                <input
                  ref={search}
                  aria-label={t(searchLabel)}
                  placeholder={t(searchLabel)}
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                />
              </div>
            )}
            <div
              id={`${id}-list`}
              className="menu-select-options"
              role="listbox"
              aria-label={t(label)}
            >
              {filtered.map((option, index) => (
                <div key={option.value} role="presentation">
                  {option.group &&
                    filtered[index - 1]?.group !== option.group && (
                      <div className="menu-select-group" data-no-i18n>
                        {option.group}
                      </div>
                    )}
                  <button
                    type="button"
                    role="option"
                    aria-label={option.label}
                    aria-selected={option.value === value}
                    disabled={option.disabled}
                    className="menu-select-option"
                    onClick={() => choose(option)}
                  >
                    <Glyph name={option.icon || icon} size={16} />
                    <span className="menu-select-option-copy" data-no-i18n>
                      <strong>{option.label}</strong>
                      {option.description && (
                        <small>{option.description}</small>
                      )}
                    </span>
                    {option.value === value && (
                      <Glyph
                        name="check"
                        size={15}
                        className="menu-select-check"
                      />
                    )}
                  </button>
                </div>
              ))}
              {!filtered.length && (
                <p className="menu-select-empty" role="status">
                  {t("No matching options.")}
                </p>
              )}
            </div>
            {(hint || footer) && (
              <div className="menu-select-footer">
                {hint && <span>{t(hint)}</span>}
                {footer}
              </div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
