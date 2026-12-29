import { useState } from "react";
import { SettingsPage } from "../../../apps/studio/src/features/settings/SettingsPage";
import { SettingsNavigation } from "../../../apps/studio/src/features/settings/SettingsNavigation";
import type { SettingsCategory } from "../../../apps/studio/src/features/settings/settings-navigation";

export function SettingsHarness() {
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
        category={category}
        searchQuery={query}
      />
    </>
  );
}
