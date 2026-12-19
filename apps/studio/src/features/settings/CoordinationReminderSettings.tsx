import { useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text } from "../../../../../packages/client-core/records";
import { Button, Toggle } from "../../../../../packages/design-system/ui";

const choices = [
  ["progress_in_conversation", "Show progress in the objective conversation"],
  ["stage_badge", "Show stage reminders on the navigation icon"],
] as const;
type Preference = (typeof choices)[number][0];

export function CoordinationReminderSettings() {
  const { api } = useClient();
  const t = useTranslation();
  const settings = useQuery("getHyperNotificationPreferences");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);
  const retry = useRef<{ change: string; key: string } | null>(null);
  const epoch = text(settings.row.database_epoch);
  const version = number(settings.row.version);
  async function change(field: Preference) {
    if (
      busy.current ||
      !epoch ||
      !version ||
      typeof settings.row[field] !== "boolean"
    )
      return;
    const value = !settings.row[field];
    const identity = JSON.stringify([epoch, version, field, value]);
    if (retry.current?.change !== identity)
      retry.current = { change: identity, key: crypto.randomUUID() };
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      await api.mutate("updateHyperNotificationPreferences", {
        body: { database_epoch: epoch, [field]: value },
        headers: {
          "If-Match": `"${version}"`,
          "Idempotency-Key": retry.current.key,
        },
      });
      retry.current = null;
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      await settings.reload().catch(() => {});
    } finally {
      busy.current = false;
      setSaving(false);
    }
  }
  return (
    <fieldset className="settings-coordination-reminders">
      <legend>{t("Coordination reminders")}</legend>
      {choices.map(([field, label]) => (
        <div className="settings-reminder-row" key={field}>
          <span>{t(label)}</span>
          <Toggle
            label={label}
            checked={settings.row[field] === true}
            disabled={
              saving ||
              !version ||
              !epoch ||
              !!settings.error ||
              typeof settings.row[field] !== "boolean"
            }
            onChange={() => void change(field)}
          />
        </div>
      ))}
      <p className="settings-section-description">
        {t(
          "Approvals, questions, blockers and final deliveries always keep their unread indicator.",
        )}
      </p>
      {settings.error ? (
        <div role="alert">
          {t(settings.error.message)}{" "}
          <Button
            icon="refresh"
            onClick={() => void settings.reload().catch(() => {})}
          >
            Retry
          </Button>
        </div>
      ) : (
        error && (
          <p role="alert" className="error-panel">
            {t(error)}
          </p>
        )
      )}
    </fieldset>
  );
}
