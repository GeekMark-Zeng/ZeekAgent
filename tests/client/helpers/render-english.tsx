import type { ReactElement } from "react";
import { render } from "@testing-library/react";
import { LanguageContext } from "../../../packages/design-system/i18n";

export function renderEnglish(element: ReactElement) {
  return render(element, {
    wrapper: ({ children }) => (
      <LanguageContext.Provider value="en">{children}</LanguageContext.Provider>
    ),
  });
}
