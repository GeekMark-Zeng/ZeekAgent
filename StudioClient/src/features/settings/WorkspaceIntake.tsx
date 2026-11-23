import { useRef, useState } from "react";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text } from "../../state/records";
import { Button, Toggle } from "../../ui";

export function WorkspaceIntake({ workspaceId }: { workspaceId: string }) {
  const { api } = useClient();
  const path = { workspace_id: workspaceId };
  const policy = useQuery("getHyperWorkspacePolicy", { path });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const submitting = useRef(false);
  const attempt = useRef<{ identity: string; key: string } | null>(null);
  const followsUser = policy.row.intake === "inherit";
  const epoch = text(policy.row.database_epoch);
  const version = number(policy.row.version);

  async function toggleIntake() {
    if (submitting.current || !epoch || !version) return;
    submitting.current = true;
    setSaving(true);
    setError("");
    const intake = followsUser ? "paused" : "inherit";
    const identity = JSON.stringify([workspaceId, epoch, version, intake]);
    if (attempt.current?.identity !== identity)
      attempt.current = { identity, key: crypto.randomUUID() };
    try {
      await api.mutate("updateHyperWorkspacePolicy", {
        path,
        body: { intake, database_epoch: epoch },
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
      <section className="settings-section-card" aria-label="HyperAgent">
        <div className="settings-section-heading">
          <div>
            <h3>Accept new HyperAgent assignments</h3>
            {policy.loaded && !policy.error && (
              <p className="settings-section-description">
                {followsUser
                  ? "This workspace follows your user dispatch setting."
                  : "New assignments wait here. Existing tasks can continue."}
              </p>
            )}
          </div>
          <Toggle
            label="Accept new HyperAgent assignments"
            checked={followsUser}
            disabled={saving || !version || !epoch || !!policy.error}
            onChange={() => void toggleIntake()}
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
      </section>
    </Localized>
  );
}
