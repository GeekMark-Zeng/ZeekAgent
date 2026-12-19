import { MenuSelect, type MenuOption } from "../shared/MenuSelect";
import type { IconName } from "../../../../../packages/design-system/ui";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import type { ReactNode } from "react";

export function ProviderSelect({
  label,
  value,
  options,
  onChange,
  icon,
  searchLabel,
  disabled,
  footer,
}: {
  label: string;
  value: string;
  options: (MenuOption & { literal?: boolean })[];
  onChange: (value: string) => void;
  icon: IconName;
  searchLabel?: string;
  disabled?: boolean;
  footer?: ReactNode;
}) {
  const t = useTranslation();
  const translated = options.map((option) => ({
    ...option,
    label: option.literal ? option.label : t(option.label),
    group: option.group ? t(option.group) : undefined,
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
      disabled={disabled}
      footer={footer}
      panelWidth="trigger"
      className="settings-picker"
    />
  );
}
