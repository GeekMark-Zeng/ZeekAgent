import { useTranslation } from "../../../../../packages/design-system/i18n";
import { isSystemFont } from "../../../../../packages/client-core/settings/preferences-model";
import { MenuSelect, type MenuOption } from "../shared/MenuSelect";
import type { SystemFontInventory } from "./use-system-fonts";

export function FontPicker({
  label,
  value,
  presets,
  inventory,
  onChange,
}: {
  label: "UI font" | "Code font";
  value: string;
  presets: Record<string, { label: string }>;
  inventory: SystemFontInventory;
  onChange: (value: string) => void;
}) {
  const t = useTranslation();
  const options: MenuOption[] = Object.entries(presets).map(([id, font]) => ({
    value: id,
    label: t(font.label),
    group: t("Font presets"),
    icon: null,
  }));
  const installed = inventory.families
    .map((family) => ({
      value: `system:${family}`,
      label: family,
      group: t("Installed fonts"),
      icon: null,
    }))
    .filter((option) => isSystemFont(option.value));
  if (
    isSystemFont(value) &&
    !installed.some((option) => option.value === value)
  )
    options.push({
      value,
      label: value.slice(7),
      group: t("Saved font"),
      icon: null,
      disabled: inventory.status === "ready",
      description:
        inventory.status === "ready"
          ? t("Not installed; using a fallback font.")
          : undefined,
    });
  options.push(...installed);
  return (
    <MenuSelect
      label={label}
      value={value}
      options={options}
      onChange={onChange}
      icon={label === "Code font" ? "code" : "typography"}
      searchLabel="Search fonts"
      className="appearance-picker"
      panelWidth="trigger"
    />
  );
}
