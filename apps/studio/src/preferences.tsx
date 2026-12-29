import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import {
  codeFonts,
  defaultPreferences,
  normalizePreferences,
  resolveFontFamily,
  uiFonts,
  type Preferences,
} from "../../../packages/client-core/settings/preferences-model";

import { useTheme } from "./use-theme";
import { LanguageContext } from "../../../packages/design-system/i18n";

const PreferencesContext = createContext<{
  preferences: Preferences;
  colorMode: ReturnType<typeof useTheme>;
  updatePreferences: (patch: Partial<Preferences>) => void;
}>({
  preferences: defaultPreferences,
  colorMode: {
    theme: "dark",
    preference: "system",
    setPreference: () => {},
  },
  updatePreferences: () => {},
});
export function PreferencesProvider({ children }: { children: ReactNode }) {
  const [preferences, setPreferences] = useState(() => {
    try {
      return normalizePreferences(
        JSON.parse(localStorage.getItem("zeek-studio-appearance") || "null"),
      );
    } catch {
      return defaultPreferences;
    }
  });
  const colorMode = useTheme(preferences);
  useEffect(() => {
    try {
      localStorage.setItem(
        "zeek-studio-appearance",
        JSON.stringify(preferences),
      );
    } catch {
      /* Preferences remain usable for this window when storage is unavailable. */
    }
    document.documentElement.lang = preferences.language;
    document.documentElement.style.setProperty(
      "--ui-font-size",
      `${preferences.uiFontSize}px`,
    );
    document.documentElement.style.setProperty(
      "--ui-font",
      resolveFontFamily(preferences.uiFont, uiFonts, uiFonts.system.family),
    );
    document.documentElement.style.setProperty(
      "--code-font",
      resolveFontFamily(
        preferences.codeFont,
        codeFonts,
        codeFonts.jetbrains.family,
      ),
    );
  }, [preferences]);
  return (
    <PreferencesContext.Provider
      value={{
        preferences,
        colorMode,
        updatePreferences: (patch) =>
          setPreferences((current) =>
            normalizePreferences({ ...current, ...patch }),
          ),
      }}
    >
      <LanguageContext.Provider value={preferences.language}>{children}</LanguageContext.Provider>
    </PreferencesContext.Provider>
  );
}
export function usePreferences() {
  return useContext(PreferencesContext);
}
