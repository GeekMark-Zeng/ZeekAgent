import type { DockviewApi } from "dockview-react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";
import { isBrowserTabId } from "../../../../../contracts/ipc/tab-contract";
import { chooseTab } from "./layout";

export function TabChooser({ api, id }: { api: DockviewApi; id: string }) {
  const t = useTranslation();
  return (
    <section className="tab-chooser" aria-label={t("New tab")}>
      <div>
        <h2>{t("New tab")}</h2>
        <p>{t("Choose what to open in this tab.")}</p>
        {(["browser", "files"] as const).map((kind) => {
          const browser = kind === "browser";
          const label = t(browser ? "New browser tab" : "File preview");
          return (
            <button
              key={kind}
              aria-label={label}
              disabled={
                browser &&
                api.panels.filter((panel) => isBrowserTabId(panel.id)).length >=
                  32
              }
              onClick={() => chooseTab(api, id, kind, t)}
            >
              <Glyph name={browser ? "globe" : "folderOpen"} size={22} />
              <span>
                <strong>{label}</strong>
                <small>
                  {t(
                    browser
                      ? "Open a webpage by address."
                      : "Browse files in the current workspace.",
                  )}
                </small>
              </span>
              <Glyph name="chevron" size={14} />
            </button>
          );
        })}
      </div>
    </section>
  );
}
