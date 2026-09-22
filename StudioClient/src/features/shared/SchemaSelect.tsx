import { useTranslation } from "../../i18n";
import { MenuSelect } from "./MenuSelect";

export function SchemaSelect({
  label,
  value,
  options,
  onChange,
  menu = false,
}: {
  label: string;
  value: string | number;
  options: { value: string | number; label: string }[];
  onChange: (value: string) => void;
  menu?: boolean;
}) {
  const t = useTranslation();
  return menu ? (
    <MenuSelect
      label={label}
      icon="settings"
      className="settings-picker"
      align="start"
      panelWidth="trigger"
      value={String(value)}
      onChange={onChange}
      options={options.map((option) => ({
        value: String(option.value),
        label: t(option.label),
        icon: null,
      }))}
    />
  ) : (
    <select
      aria-label={t(label)}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    >
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {t(option.label)}
        </option>
      ))}
    </select>
  );
}
