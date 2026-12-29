import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import type { Preferences } from "../../../packages/client-core/settings/preferences-model";

export type ThemePreference = "system" | "dark" | "light";
export type Theme = Exclude<ThemePreference, "system">;
const storageKey = "zeek-studio-theme";

function savedTheme(): ThemePreference {
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    /* The system preference remains usable when storage is unavailable. */
  }
  return "system";
}

export function useTheme({ darkPalette, lightPalette }: Preferences) {
  const media = useMemo(
    () => window.matchMedia?.("(prefers-color-scheme: dark)"),
    [],
  );
  const [preference, setPreference] = useState<ThemePreference>(savedTheme);
  const [systemDark, setSystemDark] = useState(() => media?.matches ?? false);
  useEffect(() => {
    const change = (event: MediaQueryListEvent) => setSystemDark(event.matches);
    media?.addEventListener("change", change);
    return () => media?.removeEventListener("change", change);
  }, [media]);
  const theme: Theme =
    preference === "system" ? (systemDark ? "dark" : "light") : preference;
  const palette = theme === "dark" ? darkPalette : lightPalette;
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.palette = palette;
  }, [theme, palette]);
  useEffect(() => {
    try {
      localStorage.setItem(storageKey, preference);
    } catch {
      /* Appearance still updates for this window without persistent storage. */
    }
  }, [preference]);
  return { preference, theme, setPreference };
}
