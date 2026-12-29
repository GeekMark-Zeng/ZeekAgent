import type { KeyboardEvent } from "react";
import { studioPalettes, type StudioPalette } from "../../../../../packages/client-core/settings/preferences-model";
import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { Glyph } from "../../../../../packages/design-system/ui";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import "./theme-settings.css";

const modes = [
  { value: "system", label: "Follow system", icon: "layout" },
  { value: "dark", label: "Dark", icon: "moon" },
  { value: "light", label: "Light", icon: "sun" },
] as const;

function moveSelection(event: KeyboardEvent<HTMLDivElement>) {
  const group = event.currentTarget;
  const items = Array.from(group.querySelectorAll<HTMLButtonElement>('[role="radio"]'));
  const index = items.indexOf(event.target as HTMLButtonElement);
  if (index < 0 || event.altKey || event.ctrlKey || event.metaKey) return;
  const columns = items.findIndex(item => item.offsetTop !== items[0].offsetTop);
  const step = columns > 0 ? columns : 1;
  let next: number;
  switch (event.key) {
    case "Home": next = 0; break;
    case "End": next = items.length - 1; break;
    case "ArrowLeft": next = index - 1; break;
    case "ArrowRight": next = index + 1; break;
    case "ArrowUp": next = index - step; break;
    case "ArrowDown": next = index + step; break;
    default: return;
  }
  event.preventDefault();
  const target = items[(next + items.length) % items.length];
  target.focus();
  target.click();
}

export function ThemeModePicker() {
  const { colorMode } = usePreferences();
  const t = useTranslation();
  return (
    <div className="field">
      <span>{t("Display mode")}</span>
      <div className="theme-modes" role="radiogroup" aria-label={t("Display mode")}
        ref={bindTabIndicator} onKeyDown={moveSelection}>
        {modes.map(({ value, label, icon }) => {
          const active = value === colorMode.preference;
          return (
            <button key={value} type="button" role="radio" aria-checked={active}
              data-tab-selected={active ? "" : undefined} tabIndex={active ? 0 : -1}
              onClick={() => colorMode.setPreference(value)}>
              <Glyph name={icon} size={16} />
              <span>{t(label)}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function ThemeSettings() {
  const { colorMode, preferences, updatePreferences } = usePreferences();
  const t = useTranslation();
  const dark = colorMode.theme === "dark";
  const key = dark ? "darkPalette" : "lightPalette";
  const title = t(dark ? "Dark themes" : "Light themes");
  return (
    <section className="theme-settings">
      <div className="theme-heading">
        <h3>{title}</h3>
        <span>{t("Light and dark themes are saved separately.")}</span>
      </div>
      <div className="theme-picker" role="radiogroup" aria-label={title} onKeyDown={moveSelection}>
        {(Object.keys(studioPalettes) as StudioPalette[]).map(id => {
          const active = preferences[key] === id;
          return (
            <button key={id} type="button" className="theme-choice" role="radio"
              aria-checked={active} tabIndex={active ? 0 : -1}
              onClick={() => updatePreferences({ [key]: id })}>
              <span className="theme-sample" data-palette={id} aria-hidden="true">
                <span className="theme-sample-rail"><i /><i /><i /></span>
                <code translate="no" data-no-i18n>
                  <span className="hljs-keyword">const</span> id = <span className="hljs-string">"{id}"</span>;<br />
                  <span className="hljs-title">apply</span>(id, <span className="hljs-literal">true</span>);
                </code>
              </span>
              <span className="theme-name">
                <i data-palette={id} aria-hidden="true" />
                {t(studioPalettes[id])}
                {active && <Glyph name="check" size={16} weight="bold" />}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
