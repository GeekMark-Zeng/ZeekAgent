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
  uiFont: keyof typeof uiFonts | SystemFont;
  codeFont: keyof typeof codeFonts | SystemFont;
  uiFontSize: number;
}
export const uiTextSize = { min: 12, max: 24, default: 14 } as const;
export type SystemFont = `system:${string}`;

export function isSystemFont(value: unknown): value is SystemFont {
  return (
    typeof value === "string" &&
    value.startsWith("system:") &&
    value.slice(7).trim().length > 0 &&
    value.length <= 263 &&
    !/[\u0000-\u001f\u007f]/.test(value)
  );
}

export function resolveFontFamily(
  value: string,
  presets: Record<string, { family: string }>,
  fallback: string,
): string {
  if (isSystemFont(value))
    return `${JSON.stringify(value.slice(7))}, ${fallback}`;
  return Object.hasOwn(presets, value) ? presets[value].family : fallback;
}
export const defaultPreferences: Preferences = {
  language: "zh-CN",
  uiFont: "system",
  codeFont: "jetbrains",
  uiFontSize: uiTextSize.default,
};
export function normalizePreferences(
  value: Partial<Preferences> | null,
): Preferences {
  return {
    language: value?.language === "en" ? "en" : "zh-CN",
    uiFontSize:
      typeof value?.uiFontSize === "number" && Number.isFinite(value.uiFontSize)
        ? Math.min(
            uiTextSize.max,
            Math.max(uiTextSize.min, Math.round(value.uiFontSize)),
          )
        : uiTextSize.default,
    uiFont:
      value?.uiFont &&
      (Object.hasOwn(uiFonts, value.uiFont) || isSystemFont(value.uiFont))
        ? value.uiFont
        : defaultPreferences.uiFont,
    codeFont:
      value?.codeFont &&
      (Object.hasOwn(codeFonts, value.codeFont) || isSystemFont(value.codeFont))
        ? value.codeFont
        : defaultPreferences.codeFont,
  };
}
