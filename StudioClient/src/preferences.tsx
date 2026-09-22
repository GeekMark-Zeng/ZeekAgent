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
} from "./preferences-model";

const PreferencesContext = createContext({
  preferences: defaultPreferences,
  updatePreferences: (_patch: Partial<Preferences>) => {},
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
  useEffect(() => {
    localStorage.setItem("zeek-studio-appearance", JSON.stringify(preferences));
    document.documentElement.lang = preferences.language;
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
        updatePreferences: (patch) =>
          setPreferences((current) =>
            normalizePreferences({ ...current, ...patch }),
          ),
      }}
    >
      {children}
    </PreferencesContext.Provider>
  );
}
export function usePreferences() {
  return useContext(PreferencesContext);
}
