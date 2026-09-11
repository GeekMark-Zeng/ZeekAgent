export type Language = "en" | "zh-CN";
export const uiFonts = {
  system: {
    label: "System default",
    family: '"Segoe UI", "Microsoft YaHei", -apple-system, sans-serif',
  },
  inter: {
    label: "Inter",
    family: '"Inter Variable", "Microsoft YaHei", sans-serif',
  },
  yahei: {
    label: "Microsoft YaHei / PingFang",
    family: '"Microsoft YaHei", "PingFang SC", sans-serif',
  },
  serif: {
    label: "Serif",
    family: 'Georgia, "Noto Serif CJK SC", SimSun, serif',
  },
};
export const codeFonts = {
  jetbrains: {
    label: "JetBrains Mono",
    family: '"JetBrains Mono Variable", Consolas, monospace',
  },
  fira: {
    label: "Fira Code",
    family: '"Fira Code Variable", Consolas, monospace',
  },
  consolas: { label: "Consolas / Menlo", family: "Consolas, Menlo, monospace" },
};
export interface Preferences {
  language: Language;
  uiFont: keyof typeof uiFonts;
  codeFont: keyof typeof codeFonts;
}
export const defaultPreferences: Preferences = {
  language: "zh-CN",
  uiFont: "system",
  codeFont: "jetbrains",
};
export function normalizePreferences(
  value: Partial<Preferences> | null,
): Preferences {
  return {
    language: value?.language === "en" ? "en" : "zh-CN",
    uiFont:
      value?.uiFont && Object.hasOwn(uiFonts, value.uiFont)
        ? value.uiFont
        : defaultPreferences.uiFont,
    codeFont:
      value?.codeFont && Object.hasOwn(codeFonts, value.codeFont)
        ? value.codeFont
        : defaultPreferences.codeFont,
  };
}
