import { useState } from "react";
import { usePreferences } from "./preferences";
import {
  codeFonts,
  uiFonts,
  type Language,
  type Preferences,
} from "./preferences-model";
import { CodeBlock } from "./MarkdownMessage";
import { codeExamples, languageLabels } from "./code-format";
import { Field } from "./ui";
import { Localized } from "./i18n";

export function AppearanceSettings() {
  const { preferences, updatePreferences } = usePreferences();
  const [previewLanguage, setPreviewLanguage] = useState("typescript");
  return (
    <Localized>
      <section className="appearance-settings">
        <h3>Language & typography</h3>
        <p className="muted">
          Appearance changes apply immediately and are saved on this device.
        </p>
        <div className="form-grid">
          <Field label="Interface language">
            <select
              value={preferences.language}
              onChange={(e) =>
                updatePreferences({ language: e.target.value as Language })
              }
            >
              <option value="zh-CN">Simplified Chinese</option>
              <option value="en">English</option>
            </select>
          </Field>
          <div />
          <Field label="UI font">
            <select
              value={preferences.uiFont}
              onChange={(e) =>
                updatePreferences({
                  uiFont: e.target.value as Preferences["uiFont"],
                })
              }
            >
              {Object.entries(uiFonts).map(([id, font]) => (
                <option key={id} value={id}>
                  {font.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Code font">
            <select
              value={preferences.codeFont}
              onChange={(e) =>
                updatePreferences({
                  codeFont: e.target.value as Preferences["codeFont"],
                })
              }
            >
              {Object.entries(codeFonts).map(([id, font]) => (
                <option key={id} value={id}>
                  {font.label}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <div className="font-preview">
          <span className="eyebrow">Live preview</span>
          <h2>One workspace. Your language and typography.</h2>
          <p>Read comfortably. Keep your code precise.</p>
        </div>
        <div className="code-preview-heading">
          <h4>Code preview</h4>
          <Field label="Code language">
            <select
              value={previewLanguage}
              onChange={(e) => setPreviewLanguage(e.target.value)}
            >
              {Object.keys(codeExamples).map((language) => (
                <option key={language} value={language}>
                  {languageLabels[language]}
                </option>
              ))}
            </select>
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
