import { useRef, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text } from "../../../../../packages/client-core/records";
import { Button, DialogTitle, IconButton, Toggle } from "../../../../../packages/design-system/ui";
import { useDialogPortal } from "../shared/overlay-suspension";
import { ExecutionCapacity } from "./ExecutionCapacity";

export function DispatchSettings({ close }: { close: () => void }) {
  const { api } = useClient();
  const state = useQuery("getHyperAgent");
  const t = useTranslation();
  const [enabled, setEnabled] = useState(state.row.dispatch_enabled === true);
  const [windowSize, setWindowSize] = useState(
    String(number(state.row.max_active_work_items) || 5),
  );
  const [version, setVersion] = useState(number(state.row.config_revision));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const attempt = useRef<{ value: string; key: string } | null>(null);
  const panel = useRef<HTMLElement>(null);
  const portal = useDialogPortal(panel, () => {
    if (!pending.current) close();
  });
  const count = Number(windowSize);
  const valid = /^[1-9]\d*$/.test(windowSize) && Number.isSafeInteger(count);
  async function save() {
    if (pending.current || !valid) return;
    pending.current = true;
    setSaving(true);
    setError("");
    const epoch = text(state.row.database_epoch);
    const value = JSON.stringify([epoch, version, enabled, count]);
    if (attempt.current?.value !== value)
      attempt.current = { value, key: crypto.randomUUID() };
    try {
      await api.mutate("updateHyperAgent", {
        body: {
          database_epoch: epoch,
          dispatch_enabled: enabled,
          max_active_work_items: count,
        },
        headers: {
          "If-Match": `"${version}"`,
          "Idempotency-Key": attempt.current.key,
        },
      });
      close();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      await state.reload().catch(() => {});
    } finally {
      pending.current = false;
      setSaving(false);
    }
  }
  return portal(
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget && !pending.current) close();
        }}
      >
        <section
          ref={panel}
          role="dialog"
          aria-modal="true"
          aria-label={t("Dispatch settings")}
          className="modal hyper-dispatch-settings"
        >
          <header>
            <DialogTitle icon="hyperAgent">Dispatch settings</DialogTitle>
            <IconButton
              icon="close"
              label="Close"
              disabled={saving}
              onClick={close}
            />
          </header>
          <div className="modal-body">
            <div className="hyper-dispatch-toggle">
              <span>Automatically start workspace tasks</span>
              <Toggle
                label="Automatically start workspace tasks"
                checked={enabled}
                disabled={saving}
                onChange={() => setEnabled(!enabled)}
              />
            </div>
            <p className="muted small">
              Applies to new instructions. Existing plans keep their original
              authorization.
            </p>
            <label className="hyper-dispatch-window">
              <span>Maximum active work items</span>
              <input
                inputMode="numeric"
                value={windowSize}
                disabled={saving}
                aria-invalid={!valid}
                onChange={(event) => setWindowSize(event.target.value)}
              />
            </label>
            <ExecutionCapacity snapshot={state.row.capacity} proposedLimit={valid ? count : undefined} />
            {error && <p role="alert">{error}</p>}
            {number(state.row.config_revision) !== version && (
              <Button
                disabled={saving}
                onClick={() => {
                  setVersion(number(state.row.config_revision));
                  setEnabled(state.row.dispatch_enabled === true);
                  setWindowSize(
                    String(number(state.row.max_active_work_items) || 5),
                  );
                  setError("");
                }}
              >
                Reload settings
              </Button>
            )}
          </div>
          <footer>
            <Button disabled={saving} onClick={close}>
              Cancel
            </Button>
            <Button
              primary
              disabled={
                saving ||
                !valid ||
                number(state.row.config_revision) !== version
              }
              onClick={() => void save()}
            >
              Save
            </Button>
          </footer>
        </section>
      </div>
    </Localized>,
  );
}
