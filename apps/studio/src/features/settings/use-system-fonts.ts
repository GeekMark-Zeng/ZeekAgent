import { useEffect, useState } from "react";
import { desktopAvailable } from "../../../../../packages/desktop-bridge/channel-client";
import { listSystemFonts } from "../../../../../packages/desktop-bridge/system-fonts";

export interface SystemFontInventory {
  families: string[];
  status: "loading" | "ready" | "error" | "unavailable";
  retry: () => void;
}

export function useSystemFonts(): SystemFontInventory {
  const [attempt, setAttempt] = useState(0);
  const [inventory, setInventory] = useState<
    Omit<SystemFontInventory, "retry">
  >({ families: [], status: desktopAvailable() ? "loading" : "unavailable" });
  useEffect(() => {
    if (!desktopAvailable()) return;
    const controller = new AbortController();
    setInventory({ families: [], status: "loading" });
    void listSystemFonts(controller.signal).then(
      (families) => {
        if (!controller.signal.aborted)
          setInventory({ families, status: "ready" });
      },
      () => {
        if (!controller.signal.aborted)
          setInventory({ families: [], status: "error" });
      },
    );
    return () => controller.abort();
  }, [attempt]);
  return { ...inventory, retry: () => setAttempt((current) => current + 1) };
}
