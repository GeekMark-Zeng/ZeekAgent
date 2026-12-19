import { useEffect, useRef, useState } from "react";
import {
  providerRuntime,
  type ProviderRuntimeInfo,
} from "../../../../../packages/desktop-bridge/provider-runtime-client";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Field } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import {
  canInstallSdk,
  providerSupport,
  sdkIntegrations,
} from "../../../../../packages/client-core/providers/provider-definition";

export function ProviderRuntimeSetup({
  definition,
  onReference,
}: {
  definition: RecordValue;
  onReference: (reference: string) => void;
}) {
  const { serviceConnection, endpoint, connected } = useClient();
  const id = text(definition.integration_id);
  const [info, setInfo] = useState<ProviderRuntimeInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [proxy, setProxy] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => {
    setInfo(null);
    setError("");
    return () => active.current?.abort();
  }, [id, endpoint, connected]);
  if (!sdkIntegrations.has(id)) return null;
  const run = async (action: "inspect" | "install" | "upgrade") => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    try {
      const result = await providerRuntime(
        id,
        action,
        proxy.trim(),
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setInfo(result);
      if (
        result.installed &&
        result.sdk_runtime_ref &&
        (action !== "inspect" || !definition.sdk_runtime_ref)
      )
        onReference(result.sdk_runtime_ref);
    } catch (error) {
      if (!controller.signal.aborted)
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      active.current = null;
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="provider-runtime-setup">
        <h4>Provider SDK</h4>
        {serviceConnection?.mode === "managed" && !canInstallSdk(id) ? (
          <p className="muted small">
            This SDK lock requires another platform. Use a matching CoreService
            host and an installed runtime reference.
          </p>
        ) : serviceConnection?.mode === "managed" ? (
          <>
            <p className="muted small">
              {providerSupport[id]?.bundled
                ? "SDK included with Studio. Manual upgrades download a compatible version; existing tasks keep their original runtime."
                : "Download or manually upgrade the SDK. Save the connection to apply the new version. Existing tasks keep their original runtime."}
            </p>
            <Field label="Installer proxy environment variable">
              <input
                value={proxy}
                disabled={busy}
                onChange={(event) => setProxy(event.target.value)}
                placeholder="Optional: HTTPS_PROXY"
              />
            </Field>
            <div className="actions">
              <Button
                disabled={busy || !connected}
                onClick={() => void run("inspect")}
              >
                Check SDK
              </Button>
              <Button
                disabled={busy || !connected}
                onClick={() => void run("install")}
              >
                {busy ? "Setting up SDK…" : "Install SDK"}
              </Button>
              {!!definition.sdk_runtime_ref && (
                <Button
                  disabled={busy || !connected}
                  onClick={() => void run("upgrade")}
                >
                  Upgrade SDK
                </Button>
              )}
              {busy && (
                <Button onClick={() => active.current?.abort()}>
                  Cancel setup
                </Button>
              )}
            </div>
            {info && (
              <p role="status">
                {info.installed ? "SDK installed" : "No SDK installed"} ·{" "}
                {info.version && <span data-no-i18n>{info.version} � </span>}
                {info.packages} <span>locked packages</span>
              </p>
            )}
          </>
        ) : (
          <p className="muted small">
            For an external service, install its SDK with CoreService CLI and
            enter the resulting reference in advanced settings.
          </p>
        )}
        {error && (
          <p className="error-panel" role="alert">
            {error}
          </p>
        )}
      </div>
    </Localized>
  );
}
