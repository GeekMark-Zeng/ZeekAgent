import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../i18n";
import { Glyph, type IconName } from "../../ui";
import { MenuGlyph, uniqueMenuIcons, type MenuIcon } from "./MenuGlyph";

export interface MenuOption {
  value: string;
  label: string;
  description?: string;
  group?: string;
  icon?: MenuIcon | null;
  disabled?: boolean;
}

export function MenuSelect({
  label,
  value,
  options,
  onChange,
  onOpen,
  triggerRef,
  icon,
  searchLabel,
  hint,
  disabled = false,
  busy = false,
  closeOnSelect = true,
  closeOnWindowBlur = true,
  panelWidth,
  className = "",
  footer,
  variant = "select",
  align = "end",
  showHeading = true,
}: {
  label: string;
  value: string;
  options: MenuOption[];
  onChange: (value: string) => void;
  onOpen?: () => void;
  triggerRef?: RefObject<HTMLButtonElement | null>;
  icon: IconName;
  searchLabel?: string;
  hint?: string;
  disabled?: boolean;
  busy?: boolean;
  closeOnSelect?: boolean;
  closeOnWindowBlur?: boolean;
  panelWidth?: number | "trigger";
  className?: string;
  footer?: ReactNode;
  variant?: "select" | "action";
  align?: "start" | "end";
  showHeading?: boolean;
}) {
  const t = useTranslation();
  const id = useId();
  const localTrigger = useRef<HTMLButtonElement>(null);
  const trigger = triggerRef || localTrigger;
  const blurPolicy = useRef(closeOnWindowBlur);
  blurPolicy.current = closeOnWindowBlur;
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
  const preferredWidth =
    typeof panelWidth === "number" ? panelWidth : searchLabel ? 320 : 260;
  const selected = options.find((option) => option.value === value);
  const itemRole = variant === "action" ? "menuitem" : "option";
  const itemSelector = `[role="${itemRole}"]:not(:disabled)`;
  const optionIcons = useMemo(() => uniqueMenuIcons(options), [options]);
  const iconsByValue = new Map(
    options.map((option, index) => [option.value, optionIcons[index]]),
  );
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
      if (!open) onOpen?.();
      setQuery("");
      setOpen(true);
    }
  };
  const choose = (option: MenuOption) => {
    if (disabled || busy || option.disabled) return;
    if (closeOnSelect) close(true);
    if (option.value !== value) onChange(option.value);
  };
  useLayoutEffect(() => {
    if (!open || !trigger.current || !panel.current) return;
    const anchor = trigger.current.getBoundingClientRect();
    const width = Math.min(
      panelWidth === "trigger" ? anchor.width : preferredWidth,
      window.innerWidth - 16,
    );
    // Measure wrapped content at its final width before positioning the panel.
    panel.current.style.width = `${width}px`;
    const height = panel.current.getBoundingClientRect().height;
    const above = Math.max(0, anchor.top - 16);
    const below = Math.max(0, window.innerHeight - anchor.bottom - 16);
    const upward = above >= Math.min(height, 240) || above >= below;
    const maxHeight = Math.min(380, upward ? above : below);
    const next = {
      width,
      maxHeight,
      left: Math.max(
        8,
        Math.min(
          align === "start" ? anchor.left : anchor.right - width,
          window.innerWidth - width - 8,
        ),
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
  }, [open, filtered, preferredWidth, panelWidth, footer, align]);
  useEffect(() => {
    if (!open || !positioned) return;
    if (search.current) search.current.focus();
    else {
      const target =
        panel.current?.querySelector<HTMLElement>(
          `${itemSelector}[aria-selected="true"]`,
        ) || panel.current?.querySelector<HTMLElement>(itemSelector);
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
    const blur = () => {
      if (blurPolicy.current) close();
    };
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("focusin", outside);
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", resize);
    window.addEventListener("blur", blur);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("scroll", scroll, true);
      window.removeEventListener("resize", resize);
      window.removeEventListener("blur", blur);
    };
  }, [open, positioned, itemSelector]);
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
    if (
      event.target instanceof HTMLElement &&
      event.target.closest(".menu-select-footer")
    )
      return;
    const inSearch = event.target === search.current;
    const targets = [
      ...(panel.current?.querySelectorAll<HTMLButtonElement>(itemSelector) ||
        []),
    ];
    if (
      !inSearch &&
      ["Enter", " "].includes(event.key) &&
      event.target instanceof HTMLButtonElement &&
      event.target.getAttribute("role") === itemRole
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
        aria-haspopup={variant === "action" ? "menu" : "listbox"}
        aria-expanded={open}
        aria-controls={open ? `${id}-list` : undefined}
        data-tooltip={
          open
            ? undefined
            : `${t(label)}${selected?.label || value ? `: ${selected?.label || value}` : ""}`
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
        <Glyph
          name={typeof selected?.icon === "string" ? selected.icon : icon}
          size={14}
        />
        <span className="menu-select-value" data-no-i18n>
          {selected?.label || value || t(label)}
        </span>
        <Glyph name="caret" size={11} />
      </button>
      {open &&
        createPortal(
          <div
            ref={panel}
            className={`menu-select-popover ${variant === "action" ? "menu-select-action-menu" : ""}`}
            data-menu-trigger={className}
            aria-busy={busy || undefined}
            onKeyDown={keyDown}
            style={
              position
                ? { ...position, visibility: "visible" }
                : {
                    left: 0,
                    top: 0,
                    width: Math.min(preferredWidth, window.innerWidth - 16),
                    maxHeight: 380,
                    visibility: "hidden",
                  }
            }
          >
            {showHeading && (
              <div className="menu-select-heading">
                <span>{t(label)}</span>
                <kbd>Esc</kbd>
              </div>
            )}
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
              role={variant === "action" ? "menu" : "listbox"}
              aria-label={t(label)}
            >
              {filtered.map((option, index) => (
                <div
                  key={option.value}
                  role="presentation"
                  data-option-value={option.value}
                >
                  {option.group &&
                    filtered[index - 1]?.group !== option.group && (
                      <div className="menu-select-group" data-no-i18n>
                        {option.group}
                      </div>
                    )}
                  <button
                    type="button"
                    role={itemRole}
                    aria-label={option.label}
                    aria-selected={
                      variant === "select" ? option.value === value : undefined
                    }
                    disabled={option.disabled}
                    aria-disabled={busy || option.disabled || undefined}
                    className="menu-select-option"
                    onClick={() => choose(option)}
                  >
                    {iconsByValue.get(option.value) ? (
                      <MenuGlyph icon={iconsByValue.get(option.value)!} />
                    ) : (
                      <span className="menu-glyph" aria-hidden="true" />
                    )}
                    <span className="menu-select-option-copy" data-no-i18n>
                      <strong>{option.label}</strong>
                      {option.description && (
                        <small>{option.description}</small>
                      )}
                    </span>
                    {variant === "select" && option.value === value && (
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
