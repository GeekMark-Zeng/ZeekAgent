import {
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { MenuGlyph, uniqueMenuIcons, type MenuIcon } from "./MenuGlyph";
import { useMenuSurface } from "./use-menu-surface";
import { isInputMethodKey } from "./input-method";
import { TooltipLayer } from "../../TooltipLayer";
import { OverlaySuspended } from "./overlay-suspension";

export interface MenuOption {
  value: string;
  label: string;
  description?: string;
  group?: string;
  icon?: MenuIcon | null;
  leading?: ReactNode;
  disabled?: boolean;
}

export function MenuSelect({
  label,
  value,
  options,
  onChange,
  onOpen,
  onSearchChange,
  triggerRef,
  anchorRef,
  icon,
  searchLabel,
  hint,
  disabled: triggerDisabled = false,
  busy = false,
  closeOnSelect = true,
  selectCurrent = false,
  closeOnWindowBlur = true,
  renderInWindow = false,
  panelWidth,
  className = "",
  footer,
  variant = "select",
  showHeading = true,
  triggerLabel,
}: {
  label: string;
  value: string | null;
  options: MenuOption[];
  onChange: (value: string) => void;
  onOpen?: () => void;
  onSearchChange?: (query: string) => void;
  triggerRef?: RefObject<HTMLButtonElement | null>;
  anchorRef?: RefObject<HTMLElement | null>;
  icon: IconName;
  searchLabel?: string;
  hint?: string;
  disabled?: boolean;
  busy?: boolean;
  closeOnSelect?: boolean;
  selectCurrent?: boolean;
  closeOnWindowBlur?: boolean;
  renderInWindow?: boolean;
  panelWidth?: number | "trigger";
  className?: string;
  footer?: ReactNode;
  variant?: "select" | "action";
  showHeading?: boolean;
  triggerLabel?: string;
}) {
  const t = useTranslation();
  const suspended = useContext(OverlaySuspended);
  const disabled = triggerDisabled || suspended;
  const id = useId();
  const localTrigger = useRef<HTMLButtonElement>(null);
  const trigger = triggerRef || localTrigger;
  const blurPolicy = useRef(closeOnWindowBlur);
  blurPolicy.current = closeOnWindowBlur;
  const panel = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [inputModality, setInputModality] = useState<"pointer" | "keyboard">(
    "pointer",
  );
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
      onSearchChange
        ? options
        : options.filter((option) =>
            [option.label, option.description, option.group]
              .filter(Boolean)
              .join(" ")
              .toLocaleLowerCase()
              .includes(query.trim().toLocaleLowerCase()),
          ),
    [options, query, onSearchChange],
  );
  const close = (restoreFocus = false) => {
    setOpen(false);
    if (restoreFocus) trigger.current?.focus();
  };
  const surface = useMenuSurface({
    open,
    anchor: anchorRef ?? trigger,
    panel,
    width: panelWidth === "trigger" ? "trigger" : preferredWidth,
    closeOnBlur: closeOnWindowBlur,
    renderInWindow,
    onClose: () => close(),
  });
  const show = (keyboard = false) => {
    if (!disabled) {
      if (!open) onOpen?.();
      setInputModality(keyboard ? "keyboard" : "pointer");
      setQuery("");
      setOpen(true);
    }
  };
  const choose = (option: MenuOption) => {
    if (disabled || busy || option.disabled) return;
    if (closeOnSelect) close(true);
    if (option.value !== value || selectCurrent) onChange(option.value);
  };
  useEffect(() => {
    if (!open || !surface.ready) return;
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
        (event.target as Node)?.nodeType &&
        !panel.current?.contains(event.target as Node) &&
        !trigger.current?.contains(event.target as Node)
      )
        close();
    };
    const scroll = (event: Event) => {
      if (
        (event.target as Node)?.nodeType &&
        panel.current?.contains(event.target as Node)
      )
        return;
      close();
    };
    const resize = () => close();
    const blur = () => {
      if (blurPolicy.current) close();
    };
    const documents = new Set([
      trigger.current?.ownerDocument,
      panel.current?.ownerDocument,
    ]);
    for (const owner of documents) {
      owner?.addEventListener("pointerdown", outside, true);
      owner?.addEventListener("focusin", outside);
      owner?.defaultView?.addEventListener("scroll", scroll, true);
    }
    window.addEventListener("resize", resize);
    if (!surface.native) window.addEventListener("blur", blur);
    return () => {
      for (const owner of documents) {
        owner?.removeEventListener("pointerdown", outside, true);
        owner?.removeEventListener("focusin", outside);
        owner?.defaultView?.removeEventListener("scroll", scroll, true);
      }
      window.removeEventListener("resize", resize);
      window.removeEventListener("blur", blur);
    };
  }, [open, surface.ready, surface.target, surface.native, itemSelector]);
  useEffect(() => {
    if (disabled && open) close();
  }, [disabled, open]);
  const keyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (isInputMethodKey(event.nativeEvent)) return;
    if (
      ["ArrowDown", "ArrowUp", "Home", "End", "Tab", "Enter", " "].includes(
        event.key,
      )
    )
      setInputModality("keyboard");
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
      return;
    }
    const target = event.target as HTMLElement;
    if (target.closest?.(".menu-select-footer")) return;
    const inSearch = event.target === search.current;
    const targets = [
      ...(panel.current?.querySelectorAll<HTMLButtonElement>(itemSelector) ||
        []),
    ];
    if (
      !inSearch &&
      ["Enter", " "].includes(event.key) &&
      target.tagName === "BUTTON" &&
      target.getAttribute("role") === itemRole
    ) {
      event.preventDefault();
      target.click();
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
      panel.current?.ownerDocument.activeElement as HTMLButtonElement,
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
        onClick={(event) => (open ? close() : show(event.detail === 0))}
        onKeyDown={(event) => {
          if (isInputMethodKey(event.nativeEvent)) return;
          if (open && event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            close(true);
            return;
          }
          if (["ArrowDown", "ArrowUp"].includes(event.key)) {
            event.preventDefault();
            show(true);
          }
        }}
      >
        <Glyph
          name={typeof selected?.icon === "string" ? selected.icon : icon}
          size={14}
        />
        <span className="menu-select-value" data-no-i18n>
          {triggerLabel
            ? t(triggerLabel)
            : selected?.label || value || t(label)}
        </span>
        <Glyph name="caret" size={11} />
      </button>
      {open &&
        createPortal(
          <div
            ref={panel}
            className={`menu-select-popover ${variant === "action" ? "menu-select-action-menu" : ""}`}
            data-menu-trigger={className}
            data-input-modality={inputModality}
            aria-busy={busy || undefined}
            onKeyDown={keyDown}
            onPointerDownCapture={() => setInputModality("pointer")}
            onPointerMoveCapture={() => setInputModality("pointer")}
            style={surface.style}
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
                  onChange={(event) => {
                    setQuery(event.target.value);
                    onSearchChange?.(event.target.value);
                  }}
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
                    {option.leading ||
                      (iconsByValue.get(option.value) ? (
                        <MenuGlyph icon={iconsByValue.get(option.value)!} />
                      ) : (
                        <span className="menu-glyph" aria-hidden="true" />
                      ))}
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
          surface.target,
        )}
      {open && surface.native && surface.ready && (
        <TooltipLayer ownerDocument={surface.target.ownerDocument} />
      )}
    </>
  );
}
