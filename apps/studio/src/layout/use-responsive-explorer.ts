import { useCallback, useEffect, useState } from "react";
import {
  explorerBreakpoint,
  inspectorBreakpoint,
  navigationRailReservation,
} from "./layout-breakpoints";
import {
  clampExplorerWidth,
  explorerWidthKey,
  readExplorerWidth,
} from "./explorer-width";

export function useResponsiveExplorer({
  fixedOpen = false,
}: { fixedOpen?: boolean } = {}) {
  const [expanded, setExpanded] = useState(true);
  const [viewport, setViewport] = useState(() => window.innerWidth);
  const [width, setWidth] = useState(readExplorerWidth);
  const compact =
    !fixedOpen &&
    viewport <=
      Math.max(
        explorerBreakpoint,
        width + navigationRailReservation + inspectorBreakpoint,
      );
  const limit = clampExplorerWidth(
    viewport - (fixedOpen ? navigationRailReservation + 280 : 80),
  );
  const commit = useCallback((value: number) => {
    const next = clampExplorerWidth(value);
    setWidth(next);
    try {
      localStorage.setItem(explorerWidthKey, String(next));
    } catch {
      /* Resizing remains available when local storage is unavailable. */
    }
  }, []);
  const [overlay, setOverlay] = useState(false);
  const closeOverlay = useCallback(() => setOverlay(false), []);
  useEffect(() => {
    const resize = () => setViewport(window.innerWidth);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  useEffect(closeOverlay, [compact, closeOverlay]);
  return {
    sizing: {
      width: clampExplorerWidth(width, limit),
      preferred: width,
      limit,
      resize: setWidth,
      commit,
    },
    compact,
    overlay: !fixedOpen && compact && overlay,
    visible: fixedOpen || (compact ? overlay : expanded),
    closeOverlay,
    toggle: () => {
      if (fixedOpen) return;
      compact ? setOverlay((value) => !value) : setExpanded((value) => !value);
    },
  };
}
