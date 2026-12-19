import { useContext } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import type { IconName } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "./MenuSelect";
import { ResourceInputs } from "./ResourceInputs";

export function SchemaSelect({
  label,
  value,
  options,
  onChange,
  disabled = false,
  icon = "settings",
}: {
  label: string;
  value: string | number;
  options: { value: string | number; label: string; disabled?: boolean }[];
  onChange: (value: string) => void;
  disabled?: boolean;
  icon?: IconName;
}) {
  const t = useTranslation();
  const resourceForm = useContext(ResourceInputs);
  return (
    <MenuSelect
      label={label}
      icon={icon}
      className="settings-picker"
      panelWidth="trigger"
      renderInWindow={!!resourceForm}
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
