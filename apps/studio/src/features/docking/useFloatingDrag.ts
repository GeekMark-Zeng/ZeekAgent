import { useEffect, useRef, type PointerEvent } from "react";
import type { DockviewApi } from "dockview-react";

// Dockview's pointer backend can start a group drop before the floating move
// handler sees a large first mouse delta. Reserve a plain title-bar drag for
// moving the window; Shift-title-bar and tab drags still use the docking backend.
export function useFloatingDrag(api: DockviewApi | null) {
  const release = useRef<((restore: boolean) => void) | null>(null);
  useEffect(() => () => release.current?.(false), []);
  return (event: PointerEvent<HTMLDivElement>) => {
    if (
      !api ||
      event.pointerType !== "mouse" ||
      event.button !== 0 ||
      event.shiftKey ||
      !(event.target instanceof Element) ||
      !event.target.closest(".dv-floating-titlebar")
    )
      return;
    release.current?.(true);
    api.updateOptions({ disableDnd: true });
    const finish = (restore: boolean) => {
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      window.removeEventListener("blur", end);
      release.current = null;
      if (restore) api.updateOptions({ disableDnd: false });
    };
    const end = () => finish(true);
    release.current = finish;
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    window.addEventListener("blur", end);
  };
}
