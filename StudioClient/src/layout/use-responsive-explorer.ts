import { useCallback, useEffect, useState } from "react";

export const explorerBreakpoint = 1100;

export function useResponsiveExplorer() {
  const [expanded, setExpanded] = useState(true);
  const [compact, setCompact] = useState(
    () => window.innerWidth <= explorerBreakpoint,
  );
  const [overlay, setOverlay] = useState(false);
  const closeOverlay = useCallback(() => setOverlay(false), []);
  useEffect(() => {
    const resize = () => setCompact(window.innerWidth <= explorerBreakpoint);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  useEffect(closeOverlay, [compact, closeOverlay]);
  return {
    compact,
    overlay: compact && overlay,
    visible: compact ? overlay : expanded,
    closeOverlay,
    toggle: () =>
      compact ? setOverlay((value) => !value) : setExpanded((value) => !value),
  };
}
