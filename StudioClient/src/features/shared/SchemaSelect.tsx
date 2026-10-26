import { useTranslation } from "../../i18n";
import { MenuSelect } from "./MenuSelect";

export function SchemaSelect({
  label,
  value,
  options,
  onChange,
  disabled = false,
}: {
  label: string;
  value: string | number;
  options: { value: string | number; label: string; disabled?: boolean }[];
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  const t = useTranslation();
  return (
    <MenuSelect
      label={label}
      icon="settings"
      className="settings-picker"
      panelWidth="trigger"
      value={String(value)}
      disabled={disabled}
      onChange={onChange}
      options={options.map((option) => ({
        value: String(option.value),
        label: t(option.label),
        disabled: option.disabled,
        icon: null,
      }))}
    />
  );
}
