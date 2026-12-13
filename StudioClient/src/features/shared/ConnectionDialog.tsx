import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { desktopAvailable } from "../../bridge/channel-client";
import { Button, DialogTitle, Field, IconButton } from "../../ui";
import { Localized } from "../../i18n";
import { useModalFocus } from "./use-modal-focus";
import { SchemaSelect } from "./SchemaSelect";
import { ServiceError, type ConnectionMode } from "../../bridge/protocol";
export function ConnectionDialog() {
  const {
    endpoint,
    serviceConnection,
    connect,
    connecting,
    connected,
    connectionError,
    setShowConnection,
  } = useClient();
  const [mode, setMode] = useState<ConnectionMode>(
    serviceConnection?.mode ?? "managed",
  );
  const [value, setValue] = useState(
    serviceConnection?.mode === "external" ? endpoint : "http://127.0.0.1:8765",
  );
  const errorDetails =
    connectionError instanceof ServiceError
      ? connectionError.detail.details
      : null;
  const errorLog =
    errorDetails &&
    typeof errorDetails === "object" &&
    "log_path" in errorDetails
      ? String(errorDetails.log_path)
      : null;
  const errorDataDir =
    errorDetails &&
    typeof errorDetails === "object" &&
    "data_dir" in errorDetails &&
    typeof errorDetails.data_dir === "string"
      ? errorDetails.data_dir
      : null;
  const maintenanceCommand =
    mode === "managed" &&
    connectionError instanceof ServiceError &&
    [
      "sidecar_database_upgrade_required",
      "sidecar_database_compaction_required",
    ].includes(connectionError.detail.code) &&
    errorDetails &&
    typeof errorDetails === "object" &&
    "maintenance_command" in errorDetails &&
    typeof errorDetails.maintenance_command === "string"
      ? errorDetails.maintenance_command
      : null;
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, () => setShowConnection(false));
  return (
    <Localized>
      <div className="modal-backdrop">
        <section
          ref={panel}
          className="modal service-connection"
          role="dialog"
          aria-modal="true"
          aria-label="Service connection"
        >
          <header>
            <DialogTitle icon="database">Service connection</DialogTitle>
            <IconButton
              icon="close"
              label="Close dialog"
              onClick={() => setShowConnection(false)}
            />
          </header>
          <div className="modal-body">
            <Field label="Service mode">
              <SchemaSelect
                label="Service mode"
                value={mode}
                onChange={(value) => setMode(value as ConnectionMode)}
                disabled={connecting}
                options={[
                  { value: "managed", label: "Built-in service" },
                  { value: "external", label: "External service" },
                ]}
              />
            </Field>
            {mode === "external" && (
              <Field label="Service URL">
                <input
                  value={value}
                  onChange={(e) => setValue(e.target.value)}
                />
              </Field>
            )}
            <p className="muted">
              {mode === "managed"
                ? "The built-in service starts with Studio and stops when Studio exits."
                : "Studio does not start or stop external services."}
            </p>
            {mode === "managed" && serviceConnection?.mode === "managed" && (
              <>
                <Field label="Service URL">
                  <code>{serviceConnection.endpoint}</code>
                </Field>
              </>
            )}
            {!desktopAvailable() && (
              <p className="error-panel">
                Open ZeekAgent Studio to connect to the background service.
              </p>
            )}
            {connectionError && (
              <p className="error-panel" role="alert">
                {connectionError.message}
              </p>
            )}
            {maintenanceCommand && (
              <Field label="Offline maintenance command">
                <code className="maintenance-command" data-no-i18n>
                  {maintenanceCommand}
                </code>
              </Field>
            )}
            {mode === "managed" &&
              (errorDataDir || serviceConnection?.data_dir) && (
                <Field label="Service data directory">
                  <code>{errorDataDir || serviceConnection?.data_dir}</code>
                </Field>
              )}
            {(errorLog ||
              (mode === "managed" && serviceConnection?.log_path)) && (
              <Field label="Service log">
                <code>{errorLog || serviceConnection?.log_path}</code>
              </Field>
            )}
            {serviceConnection?.diagnostic_log_path && (
              <Field label="Client diagnostic log">
                <code>{serviceConnection.diagnostic_log_path}</code>
              </Field>
            )}
            {connected && <p className="inline-result">Connected</p>}
          </div>
          <footer>
            <Button
              primary
              disabled={connecting || !desktopAvailable()}
              onClick={() =>
                void connect(mode === "external" ? value : undefined, mode)
              }
            >
              {connecting ? "Connecting…" : "Connect"}
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
