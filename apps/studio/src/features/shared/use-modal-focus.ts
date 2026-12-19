import { useEffect, useRef, type RefObject } from "react";
import { isInputMethodKey } from "./input-method";
const focusable =
  'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], [tabindex="0"]';
export function useModalFocus(
  ref: RefObject<HTMLElement | null>,
  onClose: () => void,
  enabled = true,
) {
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!enabled || !ref.current) return;
    const previous =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const panel = ref.current;
    const first =
      panel.querySelector<HTMLElement>(
        "[data-autofocus],input:not(:disabled):not([readonly]),textarea:not(:disabled),select:not(:disabled)",
      ) || panel.querySelector<HTMLElement>(focusable);
    first?.focus();
    const key = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented || isInputMethodKey(event) ||
        [...document.querySelectorAll('[aria-modal="true"]')].at(-1) !== panel
      )
        return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        close.current();
        return;
      }
      if (event.key !== "Tab") return;
      const targets = [
        ...panel.querySelectorAll<HTMLElement>(focusable),
      ].filter(
        (target) =>
          !target.hidden && !target.closest('[hidden],[aria-hidden="true"]'),
      );
      const first = targets[0],
        last = targets.at(-1);
      if (!first) {
        event.preventDefault();
        panel.focus();
        return;
      }
      if (
        event.shiftKey &&
        (document.activeElement === first ||
          !panel.contains(document.activeElement))
      ) {
        event.preventDefault();
        last?.focus();
      } else if (
        !event.shiftKey &&
        (document.activeElement === last ||
          !panel.contains(document.activeElement))
      ) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      if (previous && document.contains(previous)) previous.focus();
    };
  }, [ref, enabled]);
}
