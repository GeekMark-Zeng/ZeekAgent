import { useEffect, type RefObject } from "react";

export function useConversationHeader(
  root: RefObject<HTMLDivElement | null>,
  register?: (target: HTMLDivElement | null) => void,
) {
  useEffect(() => {
    const element = root.current;
    if (!element || !register) return;
    let current: HTMLDivElement | null = null;
    const update = () => {
      if (current?.isConnected && element.contains(current)) return;
      const found = element.querySelector<HTMLDivElement>(
        ".conversation-tabs-slot",
      );
      const next = found?.isConnected ? found : null;
      if (next === current) return;
      current = next;
      register(next);
    };
    // Dockview can replace or reparent headers outside React's ref lifecycle.
    // Ordinary transcript updates only need the constant-time connection check.
    const observer = new MutationObserver(update);
    observer.observe(element, { childList: true, subtree: true });
    update();
    return () => {
      observer.disconnect();
      register(null);
    };
  }, [root, register]);
}
