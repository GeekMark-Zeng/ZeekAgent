import { useState } from "react";
import { usePreferences } from "./preferences";
import {
  codeFonts,
  uiFonts,
  type Language,
  type Preferences,
} from "../../../packages/client-core/settings/preferences-model";
import { CodeBlock } from "./MarkdownMessage";
import { codeExamples, languageLabels } from "./code-format";
import { Field } from "../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../packages/design-system/i18n";
import { MenuSelect } from "./features/shared/MenuSelect";
import { FontPicker } from "./features/settings/FontPicker";
import { useSystemFonts } from "./features/settings/use-system-fonts";
import { ThemeModePicker, ThemeSettings } from "./features/settings/ThemeSettings";
import { TextSizeSettings } from "./features/settings/TextSizeSettings";
import "./styles/appearance.css";

export function AppearanceSettings() {
  const { preferences, updatePreferences } = usePreferences();
  const [previewLanguage, setPreviewLanguage] = useState("typescript");
  const inventory = useSystemFonts();
  const t = useTranslation();
  return (
    <Localized>
      <section className="appearance-settings">
        <p className="muted">
          Appearance changes apply immediately and are saved on this device.
        </p>
        <div className="form-grid appearance-options">
          <ThemeModePicker />
          <Field label="Interface language">
            <MenuSelect
              label="Interface language"
              icon="language"
              className="appearance-picker"
              panelWidth="trigger"
              value={preferences.language}
              onChange={(value) =>
                updatePreferences({ language: value as Language })
              }
              options={[
                { value: "zh-CN", label: t("Simplified Chinese"), icon: null },
                { value: "en", label: "English", icon: null },
              ]}
            />
          </Field>
        </div>
        <ThemeSettings />
        <h3>Typography</h3>
        <div className="form-grid">
          <Field label="UI font">
            <FontPicker
              label="UI font"
              value={preferences.uiFont}
              presets={uiFonts}
              inventory={inventory}
              onChange={(value) =>
                updatePreferences({
                  uiFont: value as Preferences["uiFont"],
                })
              }
            />
          </Field>
          <Field label="Code font">
            <FontPicker
              label="Code font"
              value={preferences.codeFont}
              presets={codeFonts}
              inventory={inventory}
              onChange={(value) =>
                updatePreferences({
                  codeFont: value as Preferences["codeFont"],
                })
              }
            />
          </Field>
        </div>
        {inventory.status !== "ready" && (
          <div className="font-inventory-status" role="status">
            {inventory.status === "loading" && (
              <span>Loading installed fonts...</span>
            )}
            {inventory.status === "unavailable" && (
              <span>Open the desktop app to browse installed fonts.</span>
            )}
            {inventory.status === "error" && (
              <>
                <span>Could not load installed fonts.</span>
                <button type="button" onClick={inventory.retry}>
                  Retry font discovery
                </button>
              </>
            )}
          </div>
        )}
        <TextSizeSettings />
        <div className="font-preview">
          <span className="eyebrow">Live preview</span>
          <h2>One workspace. Your language and typography.</h2>
          <p>Read comfortably. Keep your code precise.</p>
        </div>
        <div className="code-preview-heading">
          <h4>Code preview</h4>
          <Field label="Code language">
            <MenuSelect
              label="Code language"
              icon="code"
              className="appearance-picker"
              panelWidth="trigger"
              value={previewLanguage}
              onChange={setPreviewLanguage}
              options={Object.keys(codeExamples).map((language) => ({
                value: language,
                label: languageLabels[language],
                icon: null,
              }))}
            />
          </Field>
        </div>
        <CodeBlock
          code={codeExamples[previewLanguage]}
          language={previewLanguage}
        />
      </section>
    </Localized>
  );
}
