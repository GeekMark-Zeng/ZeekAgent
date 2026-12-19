import { useRef, useState } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text } from "../../../../../packages/client-core/records";
import { Button, Toggle } from "../../../../../packages/design-system/ui";
import { CoordinationReminderSettings } from "./CoordinationReminderSettings";

export function CoordinationAvailability({ workspaceId }: { workspaceId?: string }) {
  const { api } = useClient();
  const options = workspaceId ? { path: { workspace_id: workspaceId } } : {};
  const policy = useQuery(workspaceId ? "getHyperWorkspacePolicy" : "getHyperAgent", options);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const submitting = useRef(false);
  const attempt = useRef<{ identity: string; key: string } | null>(null);
  const enabled = workspaceId ? policy.row.intake === "inherit" : policy.row.enabled === true;
  const epoch = text(policy.row.database_epoch);
  const version = number(workspaceId ? policy.row.version : policy.row.config_revision);
  const label = workspaceId ? "Accept new HyperAgent assignments" : "Enable HyperAgent";
  const messages = workspaceId
    ? {
        on: "This workspace follows your user dispatch setting.",
        off: "New assignments wait here. Existing tasks can continue.",
      }
    : {
        on: "Plan objectives and analyze workspace reports. Automatic dispatch is configured separately.",
        off: "New coordination is paused. Existing workspace tasks can continue.",
      };
  const supported = workspaceId ? typeof policy.row.intake === "string" : typeof policy.row.enabled === "boolean";

  async function toggle() {
    if (submitting.current || !epoch || !version) return;
    submitting.current = true;
    setSaving(true);
    setError("");
    const identity = JSON.stringify([workspaceId, epoch, version, !enabled]);
    if (attempt.current?.identity !== identity)
      attempt.current = { identity, key: crypto.randomUUID() };
    try {
      await api.mutate(workspaceId ? "updateHyperWorkspacePolicy" : "updateHyperAgent", {
        ...options,
        body: workspaceId
          ? { intake: enabled ? "paused" : "inherit", database_epoch: epoch }
          : { enabled: !enabled, database_epoch: epoch },
        headers: {
          "If-Match": `"${version}"`,
          "Idempotency-Key": attempt.current.key,
        },
      });
      attempt.current = null;
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      await policy.reload().catch(() => {});
    } finally {
      submitting.current = false;
      setSaving(false);
    }
  }

  return (
    <Localized>
      <section className={workspaceId ? "settings-section-card" : "settings-global-coordination"} aria-label="HyperAgent">
        <div className="settings-section-heading">
          <div>
            <h3>{label}</h3>
            {policy.loaded && !policy.error && (
              <p className="settings-section-description">
                {enabled ? messages.on : messages.off}
              </p>
            )}
          </div>
          <Toggle
            label={label}
            checked={enabled}
            disabled={saving || !version || !epoch || !!policy.error || !supported}
            onChange={() => void toggle()}
          />
        </div>
        {!policy.loaded && !policy.error && <p role="status">Loading…</p>}
        {policy.error ? (
          <div role="alert">
            <p>{policy.error.message}</p>
            <Button
              icon="refresh"
              onClick={() => void policy.reload().catch(() => {})}
            >
              Retry
            </Button>
          </div>
        ) : (
          error && (
            <p role="alert" className="error-panel">
              {error}
            </p>
          )
        )}
        {!workspaceId && <CoordinationReminderSettings />}
      </section>
    </Localized>
  );
}
