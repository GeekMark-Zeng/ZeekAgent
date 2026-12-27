import { useTranslation } from "../../../../../packages/design-system/i18n";
import type { IconName } from "../../../../../packages/design-system/ui";
import { MenuSelect, type MenuOption } from "../shared/MenuSelect";

export function SettingsReferencePicker({
  label,
  value,
  options,
  defaultLabel,
  searchLabel,
  icon,
  onChange,
}: {
  label: string;
  value: string;
  options: Pick<MenuOption, "value" | "label">[];
  defaultLabel: string;
  searchLabel: string;
  icon: IconName;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslation();
  const choices: MenuOption[] = [
    { value: "", label: t(defaultLabel), icon: "sparkle" },
    ...options.map((option) => ({ ...option, icon: null })),
  ];
  if (value && !options.some((option) => option.value === value))
    choices.splice(1, 0, {
      value,
      label: value,
      description: t("Saved selection; currently unavailable."),
      icon: "warning",
      disabled: true,
    });
  return (
    <MenuSelect
      renderInWindow
      label={label}
      value={value}
      options={choices}
      onChange={(next) => onChange(next || null)}
      icon={icon}
      searchLabel={searchLabel}
      panelWidth="trigger"
      className="settings-picker"
    />
  );
}
