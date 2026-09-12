import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { desktopAvailable } from "../../bridge/channel-client";
import { Button, Field, IconButton } from "../../ui";
import { Localized } from "../../i18n";
import { useModalFocus } from "./use-modal-focus";
export function ConnectionDialog() {
  const {
    endpoint,
    connect,
    connecting,
    connected,
    connectionError,
    setShowConnection,
  } = useClient();
  const [value, setValue] = useState(endpoint);
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, () => setShowConnection(false));
  return (
    <Localized>
      <div className="modal-backdrop">
        <section
          ref={panel}
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label="CoreService connection"
        >
          <header>
            <h2>CoreService connection</h2>
            <IconButton
              icon="close"
              label="Close dialog"
              onClick={() => setShowConnection(false)}
            />
          </header>
          <div className="modal-body">
            <Field label="Service URL">
              <input value={value} onChange={(e) => setValue(e.target.value)} />
            </Field>
            <p className="muted">
              CoreService runs independently on this device. Closing Studio
              keeps your tasks running.
            </p>
            {!desktopAvailable() && (
              <p className="error-panel">
                Open ZeekAgent Studio to connect to CoreService.
              </p>
            )}
            {connectionError && (
              <p className="error-panel" role="alert">
                {connectionError.message}
              </p>
            )}
            {connected && <p className="inline-result">Connected</p>}
          </div>
          <footer>
            <Button
              primary
              disabled={connecting || !desktopAvailable()}
              onClick={() => void connect(value)}
            >
              {connecting ? "Connecting…" : "Connect"}
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
