import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { captureConnection, serviceScope } from "../../../../../packages/client-core/service-scope";
import { useQuery } from "../../state/queries";
import { nameOf, record, text, versionHeaders } from "../../../../../packages/client-core/records";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { Button, IconButton } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import { useModalFocus } from "../shared/use-modal-focus";

function SessionReference({
  id,
  providerId,
  providerName,
  onCleared,
  disabled,
  onBusy,
}: {
  id: string;
  providerId: string;
  providerName: string;
  onCleared: () => void;
  disabled: boolean;
  onBusy: (value: boolean) => void;
}) {
  const client = useClient();
  const { api, connected } = client;
  const currentConnection = useRef(client);
  currentConnection.current = client;
  const session = useQuery("getSession", { path: { session_id: id } });
  const [error, setError] = useState("");
  const pending = useRef(false);
  const clear = async () => {
    if (pending.current || !connected) return;
    pending.current = true;
    onBusy(true);
    setError("");
    const ownsConnection = captureConnection(client);
    const canContinue = () =>
      currentConnection.current.connected &&
      ownsConnection(currentConnection.current);
    try {
      const current = record(
        await api.read("getSession", { path: { session_id: id } }, true),
      );
      if (!canContinue()) return;
      const selected = decodeURIComponent(
        text(current.model_ref).split("/")[0],
      );
      if (![providerId, providerName].includes(selected)) {
        onCleared();
        return;
      }
      await api.mutate("patchSession", {
        path: { session_id: id },
        headers: versionHeaders(current),
        body: { model_ref: null },
      });
      if (!canContinue()) return;
      onCleared();
    } catch (error) {
      if (canContinue())
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      pending.current = false;
      onBusy(false);
    }
  };
  return (
    <li>
      <strong data-no-i18n>{nameOf(session.row) || id}</strong>
      <p className="muted small">
        This session still selects this provider. Clearing the selection keeps
        its session history.
      </p>
      <Button
        disabled={disabled || !session.row.id || !connected}
        onClick={() => void clear()}
      >
        Clear session model selection
      </Button>
      {(error || session.error) && (
        <p className="error-panel" role="alert">
          {error || session.error?.message}
        </p>
      )}
    </li>
  );
}

function referenceDescription(value: string): [string, string] {
  const [kind, section] = value.split(":");
  if (kind === "configuration")
    return [
      section === "user" ? "User settings" : "Model settings",
      "Change the configured model before deleting this provider.",
    ];
  if (kind === "run" || kind === "job")
    return [
      "Active task",
      "Wait for the task to finish or cancel it before deleting this provider.",
    ];
  if (kind === "agent")
    return [
      "Agent configuration",
      "Select another model in this agent's settings.",
    ];
  if (kind === "fallback" || kind === "wrapper")
    return [
      "Another provider",
      "Remove this reference from the other provider's model settings.",
    ];
  return [
    "Workflow or configuration",
    "Remove this provider reference before retrying deletion.",
  ];
}

export function ProviderDeleteDialog() {
  const client = useClient();
  const { api, dialog, connected, endpoint, closeDialog } = client;
  const scope = serviceScope(client);
  const id = text(dialog?.options?.path?.provider_id);
  const [origin] = useState(scope);
  const query = useQuery(
    "getProvider",
    { path: { provider_id: id } },
    !!id && scope === origin,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dependencies, setDependencies] = useState<string[]>([]);
  const pending = useRef(false);
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    return () => {
      generation.current++;
    };
  }, [api, endpoint, scope, connected]);
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, () => {
    if (!pending.current && !busy) closeDialog();
  });
  const blocked = busy || !connected || scope !== origin;
  const remove = async () => {
    if (blocked || pending.current || !query.row.id) return;
    pending.current = true;
    setBusy(true);
    setError("");
    const stamp = generation.current;
    try {
      await api.mutate("deleteProvider", {
        path: { provider_id: id },
        headers: versionHeaders(query.row),
      });
      if (generation.current !== stamp) return;
      dialog?.onSuccess?.({});
      closeDialog();
    } catch (error) {
      if (generation.current !== stamp) return;
      const refs =
        error instanceof ServiceError
          ? record(error.detail.details).dependencies
          : null;
      if (Array.isArray(refs))
        setDependencies(
          refs.filter((value): value is string => typeof value === "string"),
        );
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget && !busy) closeDialog();
        }}
      >
        <section
          ref={panel}
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label="Delete provider"
        >
          <header>
            <h2>Delete provider</h2>
            <IconButton
              icon="close"
              label="Close dialog"
              disabled={busy}
              onClick={closeDialog}
            />
          </header>
          <div className="modal-body">
            <h3 data-no-i18n>{nameOf(query.row)}</h3>
            <p>
              Remove this provider connection. Existing session history and
              saved results are kept.
            </p>
            {endpoint !== origin && (
              <p className="error-panel" role="alert">
                The service connection changed. Reopen this form before
                continuing.
              </p>
            )}
            {(error || query.error) && (
              <p className="error-panel" role="alert">
                {error || query.error?.message}
              </p>
            )}
            {!!dependencies.length && (
              <>
                <p>
                  This provider is still selected by the following resources.
                  Resolve these references, then retry deletion.
                </p>
                <ul className="provider-reference-list">
                  {dependencies.map((value) => {
                    if (value.startsWith("session:"))
                      return (
                        <SessionReference
                          key={value}
                          id={value.slice(8)}
                          providerId={id}
                          providerName={text(record(query.row.definition).name)}
                          disabled={blocked}
                          onBusy={setBusy}
                          onCleared={() => {
                            setDependencies((items) =>
                              items.filter((item) => item !== value),
                            );
                            setError("");
                          }}
                        />
                      );
                    const [label, description] = referenceDescription(value);
                    return (
                      <li key={value}>
                        <strong>{label}</strong>
                        <p className="muted small">{description}</p>
                        <code data-no-i18n>{value}</code>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </div>
          <footer>
            <Button disabled={busy} onClick={closeDialog}>
              Close
            </Button>
            <Button
              primary
              disabled={blocked || !query.row.id}
              onClick={() => void remove()}
            >
              Delete provider
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
