import { useId } from "react";
import { Localized } from "../../i18n";
import { usePreferences } from "../../preferences";
import { uiTextSize } from "../../preferences-model";

export function TextSizeSettings() {
  const { preferences, updatePreferences } = usePreferences();
  const id = useId();
  return (
    <Localized>
      <div className="text-size-settings">
        <div className="text-size-heading">
          <label htmlFor={id}>UI text size</label>
          <output htmlFor={id} data-no-i18n>
            {Number(preferences.uiFontSize.toFixed(2))} px
          </output>
          <button
            type="button"
            onClick={() =>
              updatePreferences({ uiFontSize: uiTextSize.default })
            }
          >
            Reset text size
          </button>
        </div>
        <input
          id={id}
          aria-label="UI text size"
          type="range"
          min={uiTextSize.min}
          max={uiTextSize.max}
          step="any"
          value={preferences.uiFontSize}
          onChange={(event) =>
            updatePreferences({ uiFontSize: event.target.valueAsNumber })
          }
          aria-valuetext={`${Number(preferences.uiFontSize.toFixed(2))} px`}
        />
        <div className="text-size-limits" aria-hidden="true" data-no-i18n>
          <span>{uiTextSize.min} px</span>
          <span>{uiTextSize.max} px</span>
        </div>
        <p className="muted">
          Adjust all interface text continuously. Changes apply immediately.
        </p>
      </div>
    </Localized>
  );
}
