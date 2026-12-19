import { useState } from "react";
import { SettingsPage } from "../../../apps/studio/src/features/settings/SettingsPage";
import { SettingsNavigation } from "../../../apps/studio/src/features/settings/SettingsNavigation";
import type { SettingsCategory } from "../../../apps/studio/src/features/settings/settings-navigation";
import type { ThemePreference } from "../../../apps/studio/src/use-theme";

export function SettingsHarness({
  theme,
  setTheme,
}: {
  theme: ThemePreference;
  setTheme: (value: ThemePreference) => void;
}) {
  const [category, setCategory] = useState<SettingsCategory>("General");
  const [query, setQuery] = useState("");
  return (
    <>
      <SettingsNavigation
        category={category}
        onSelect={setCategory}
        query={query}
        onQueryChange={setQuery}
      />
      <SettingsPage
        theme={theme}
        setTheme={setTheme}
        category={category}
        searchQuery={query}
      />
    </>
  );
}
