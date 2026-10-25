import { Glyph, type IconName } from "../../ui";
import { Localized } from "../../i18n";
import type { ThemePreference } from "../../use-theme";
import "./theme-settings.css";

const options: {
  value: ThemePreference;
  label: string;
  description: string;
  icon: IconName;
}[] = [
  {
    value: "system",
    label: "Follow system",
    description: "Match your device appearance.",
    icon: "layout",
  },
  {
    value: "dark",
    label: "Dark",
    description: "Graphite surfaces, cool blue accents",
    icon: "moon",
  },
  {
    value: "light",
    label: "Light",
    description: "Clear surfaces, balanced contrast",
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
        <p className="settings-section-description">
          Choose an appearance, or follow your system.
        </p>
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
              <Glyph name={option.icon} size={24} />
              <span>
                <strong>{option.label}</strong>
                <small>{option.description}</small>
              </span>
              {value === option.value && <Glyph name="check" size={16} />}
            </button>
          ))}
        </div>
      </section>
    </Localized>
  );
}
