import { MenuSelect, type MenuOption } from "../shared/MenuSelect";
import type { IconName } from "../../ui";
import { useTranslation } from "../../i18n";

export function ProviderSelect({
  label,
  value,
  options,
  onChange,
  icon,
  searchLabel,
}: {
  label: string;
  value: string;
  options: (MenuOption & { literal?: boolean })[];
  onChange: (value: string) => void;
  icon: IconName;
  searchLabel?: string;
}) {
  const t = useTranslation();
  const translated = options.map((option) => ({
    ...option,
    label: option.literal ? option.label : t(option.label),
  }));
  const choices = options.some((option) => option.value === value)
    ? translated
    : [{ value, label: value || t("Not set") }, ...translated];
  return (
    <MenuSelect
      label={label}
      value={value}
      options={choices}
      onChange={onChange}
      icon={icon}
      searchLabel={searchLabel}
      panelWidth="trigger"
      align="start"
      className="settings-picker"
    />
  );
}
