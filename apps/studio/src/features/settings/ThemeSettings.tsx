import { Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import type { ThemePreference } from "../../use-theme";
import "./theme-settings.css";

const options: {
  value: ThemePreference;
  label: string;
  icon: IconName;
}[] = [
  {
    value: "system",
    label: "Follow system",
    icon: "layout",
  },
  {
    value: "dark",
    label: "Dark",
    icon: "moon",
  },
  {
    value: "light",
    label: "Light",
    icon: "sun",
  },
];

export function ThemeSettings({
  value,
  onChange,
}: {
  value: ThemePreference;
  onChange: (value: ThemePreference) => void;
}) {
  return (
    <Localized>
      <section className="theme-settings">
        <h3>Appearance</h3>
        <div
          className="theme-picker"
          role="radiogroup"
          aria-label="Color theme"
        >
          {options.map((option, index) => (
            <button
              type="button"
              key={option.value}
              role="radio"
              aria-label={option.label}
              aria-checked={value === option.value}
              tabIndex={value === option.value ? 0 : -1}
              className={`theme-choice ${value === option.value ? "selected" : ""}`}
              onClick={() => onChange(option.value)}
              onKeyDown={(event) => {
                const next = ["ArrowRight", "ArrowDown"].includes(event.key)
                  ? (index + 1) % options.length
                  : ["ArrowLeft", "ArrowUp"].includes(event.key)
                    ? (index + options.length - 1) % options.length
                    : -1;
                if (next < 0) return;
                event.preventDefault();
                onChange(options[next].value);
                (
                  event.currentTarget.parentElement?.children[
                    next
                  ] as HTMLButtonElement
                )?.focus();
              }}
            >
              <span className="theme-preview" aria-hidden="true">
                {(option.value === "system" ? ["dark", "light"] : [option.value]).map(palette => (
                  <span className="theme-sample" key={palette} data-studio-palette={palette}>
                    <span>Aa</span>
                    <i />
                  </span>
                ))}
              </span>
              <Glyph name={option.icon} size={17} />
              <strong>{option.label}</strong>
              {value === option.value && <Glyph name="check" size={16} />}
            </button>
          ))}
        </div>
      </section>
    </Localized>
  );
}
