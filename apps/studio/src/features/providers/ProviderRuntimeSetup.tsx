import { useEffect, useRef, useState } from "react";
import { providerRuntime } from "../../../../../packages/desktop-bridge/provider-runtime-client";
import { useClient } from "../../state/client-context";
import { providerSupport } from "../../../../../packages/client-core/providers/provider-definition";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";

export const azureCliRestriction =
  "Azure CLI sign-in is disabled. This build cannot verify the CLI and its modules. Select another Azure identity.";

// Inspect only the protocol and authentication mode. The desktop command
// never receives a provider URL, annotation, credential or profile path.
export async function inspectLocalAdapter(definition: RecordValue, signal: AbortSignal) {
  const id = text(definition.integration_id);
  const info = await providerRuntime(id, signal);
  if (signal.aborted) throw new Error("Local adapter check cancelled.");
  if (info.integration_id !== id || info.adapter !== "native" ||
      !info.protocols.some((route) => route.protocol === definition.protocol && route.available))
    throw new Error("This protocol is unavailable in the built-in service.");
  const identity = text(record(definition.cloud_identity).mode);
  if (identity === "azure_cli") throw new Error(azureCliRestriction);
  if (info.restricted_identities.includes(identity))
    throw new Error("This identity is unavailable in the built-in service. Choose another identity.");
  return info;
}

export function ProviderRuntimeSetup({ definition }: { definition: RecordValue }) {
  const { serviceConnection, endpoint, connected } = useClient();
  const id = text(definition.integration_id);
  const identity = text(record(definition.cloud_identity).mode);
  const [version, setVersion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => {
    setVersion("");
    setError("");
    setBusy(false);
    return () => {
      active.current?.abort();
      active.current = null;
    };
  }, [id, definition.protocol, identity, endpoint, serviceConnection, connected]);
  if (!providerSupport[id] || serviceConnection?.mode !== "managed") return null;
  const run = async () => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setVersion("");
    setError("");
    setBusy(true);
    try {
      const info = await inspectLocalAdapter(definition, controller.signal);
      if (!controller.signal.aborted) setVersion(info.version);
    } catch (reason) {
      if (!controller.signal.aborted)
        setError(reason instanceof Error ? reason.message : "The local adapter could not be inspected.");
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  };
  return (
    <Localized>
      <div className="settings-action-row">
        <Button onClick={() => void run()} disabled={!connected || busy}>
          {busy ? "Checking adapter…" : "Check local adapter"}
        </Button>
        {version && (
          <span role="status" className="muted small">
            <span>Local adapter available</span> · <span data-no-i18n>{version}</span>
          </span>
        )}
        {error && <span role="alert" className="error-panel">{error}</span>}
      </div>
    </Localized>
  );
}
