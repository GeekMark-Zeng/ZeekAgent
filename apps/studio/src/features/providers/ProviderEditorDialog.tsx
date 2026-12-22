import { useEffect, useMemo, useRef, useState } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import {
  record,
  stableKey,
  text,
  versionHeaders,
  records,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { validateBody } from "../../../../../packages/client-core/settings/schema-tools";
import { captureConnection } from "../../../../../packages/client-core/service-scope";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { Button, DialogTitle, IconButton } from "../../../../../packages/design-system/ui";
import { useModalFocus } from "../shared/use-modal-focus";
import {
  ProviderAuthentication,
  type ProviderAuthDraft,
} from "./ProviderAuthentication";
import { ProviderCreateFields } from "./ProviderCreateFields";
import {
  providerDefinitionIssues,
  providerIntegrationIssues,
  providerUsesCredential,
  providerWriteScope,
} from "../../../../../packages/client-core/providers/provider-definition";
import { credentialHint } from "../../../../../packages/client-core/providers/provider-options";
import { useQuery } from "../../state/queries";
import { BuiltinProviderFields } from "./BuiltinProviderFields";
import { inspectLocalAdapter } from "./ProviderRuntimeSetup";

export function ProviderEditorDialog({
  provider: currentProvider,
}: {
  provider?: RecordValue;
}) {
  const provider = useRef(
    currentProvider ? structuredClone(currentProvider) : undefined,
  ).current;
  const {
    api,
    dialog,
    workspaceId,
    closeDialog,
    notice,
    endpoint,
    connected,
    serviceConnection,
    openAction,
  } = useClient();
  const expectedHeaders = useRef({
    ...versionHeaders(provider),
    ...dialog?.options?.headers,
  }).current;
  const editing = !!provider;
  const initial: RecordValue = {
    ...(provider
      ? { definition: provider.definition, enabled: provider.enabled }
      : {}),
    ...record(dialog?.initial ?? dialog?.options?.body),
  };
  const writeScope = editing
    ? providerWriteScope(provider)
    : (initial.write_scope ??
      (workspaceId
        ? { scope: "workspace", workspace_id: workspaceId }
        : { scope: "user" }));
  const builtinId = text(record(initial.definition).integration_id);
  const integration = useQuery(
    "getProviderIntegration",
    { path: { integration_id: builtinId } },
    !!builtinId,
  );
  const inspection = useRef<AbortController | null>(null);
  const [body, setBody] = useState<RecordValue>(() => ({
    ...initial,
    definition: {
      name: "",
      protocol: "openai_responses",
      base_url: "https://api.openai.com/v1",
      model_profiles: [],
      ...record(initial.definition),
    },
    write_scope: writeScope,
    enabled: initial.enabled ?? true,
  }));
  const [auth, setAuth] = useState<ProviderAuthDraft>(() => ({
    mode:
      editing && text(record(initial.definition).credential_ref)
        ? "keep"
        : text(record(initial.definition).credential_ref)
          ? "reference"
          : builtinId === "chatollama"
            ? "none"
            : "key",
    secret: "",
    envVar: "",
    reference: text(record(initial.definition).credential_ref),
  }));
  const [scopeBaseline] = useState(() => stableKey({ body, auth }));
  const scopeDirty = stableKey({ body, auth }) !== scopeBaseline;
  const [savedCredential, setSavedCredential] = useState("");
  const [busy, setBusy] = useState(false);
  const [connectionChanged, setConnectionChanged] = useState(false);
  const [phase, setPhase] = useState("");
  const [error, setError] = useState("");
  const [issues, setIssues] = useState<string[]>([]);
  const panel = useRef<HTMLElement>(null);
  const pending = useRef(false);
  const generation = useRef(0);
  const [connectionAtOpen] = useState(() => captureConnection({ api, endpoint, serviceConnection }));
  const [connectedAtOpen] = useState(connected);
  const connectionEpoch = api.connectionGeneration;
  const providerAttempt = useRef({ signature: "", requestId: "" });
  const scopeKey = stableKey(body.write_scope);
  const credentialRequestId = useMemo(
    () => crypto.randomUUID(),
    [auth, scopeKey],
  );
  const invalidate = () => {
    setConnectionChanged(true);
    setAuth({ mode: "none", secret: "", reference: "", envVar: "" });
    setError("The service connection changed. Reopen this form before continuing.");
  };
  useEffect(() => {
    generation.current++;
    if (!connectionAtOpen({ api, endpoint, serviceConnection }) || connectedAtOpen !== connected)
      invalidate();
    return () => {
      generation.current++;
      inspection.current?.abort();
    };
  }, [api, endpoint, connected, serviceConnection, connectionEpoch]);
  useModalFocus(panel, () => {
    if (!pending.current) closeDialog();
  });
  const usesCredential = providerUsesCredential(record(body.definition));
  const authentication = usesCredential ? (
    <>
      <ProviderAuthentication
        value={auth}
        onChange={setAuth}
        allowKeep={editing}
      />
      <Localized>
        <p className="muted small">{credentialHint(record(body.definition))}</p>
      </Localized>
    </>
  ) : (
    <Localized>
      <p className="inline-notice">
        This identity source uses no stored API key. Credentials are resolved on
        the CoreService host.
      </p>
    </Localized>
  );

  const save = async () => {
    if (pending.current || connectionChanged) return;
    if (!connectionAtOpen({ api, endpoint, serviceConnection })) return invalidate();
    setError("");
    const invalid = [
      ...(panel.current?.querySelectorAll<
        HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement
      >("input, textarea, select") || []),
    ].find((input) => !input.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    const submitted: RecordValue & { definition: RecordValue } = {
      ...body,
      definition: {
        ...record(body.definition),
        credential_ref:
          usesCredential && (auth.mode === "reference" || auth.mode === "keep")
            ? auth.reference.trim()
            : null,
      },
    };
    if (
      builtinId &&
      (!integration.loaded ||
        integration.row.implementation_status !== "available" ||
        submitted.definition.integration_id !== builtinId ||
        !(
          Array.isArray(integration.row.supported_protocols) &&
          integration.row.supported_protocols.includes(
            submitted.definition.protocol,
          )
        ))
    ) {
      setError(
        "The selected built-in integration is unavailable or does not support this protocol.",
      );
      return;
    }
    const credentialBody =
      usesCredential && auth.mode === "key"
        ? {
            source: "system_keyring",
            kind: "provider_api_key",
            write_scope: body.write_scope,
            secret: auth.secret,
          }
        : usesCredential && auth.mode === "env"
          ? {
              source: "env",
              kind: "provider_api_key",
              write_scope: body.write_scope,
              env_var: auth.envVar,
            }
          : null;
    const checked = structuredClone(submitted);
    if (credentialBody)
      checked.definition.credential_ref = "credential_pending";
    const errors = [
      ...validateBody(
        editing ? "patchProvider" : "createProvider",
        editing
          ? { definition: checked.definition, enabled: checked.enabled }
          : checked,
      ),
      ...providerIntegrationIssues(checked.definition),
      ...(credentialBody
        ? validateBody("createCredential", credentialBody)
        : []),
    ];
    setIssues([...new Set(errors)]);
    if (errors.length) return;
    pending.current = true;
    setBusy(true);
    const started = generation.current;
    const isCurrent = () => started === generation.current && connectionAtOpen({ api, endpoint, serviceConnection });
    try {
      if (serviceConnection?.mode === "managed" && submitted.definition.integration_id) {
        const controller = new AbortController();
        inspection.current = controller;
        setPhase("Checking adapter…");
        await inspectLocalAdapter(submitted.definition, controller.signal);
        if (!isCurrent()) return;
      }
      if (credentialBody) {
        setPhase("Saving credential…");
        const credential = record(
          (
            await api.mutate("createCredential", {
              body: credentialBody,
              requestId: credentialRequestId,
            })
          ).data,
        );
        if (!isCurrent()) return;
        const id = text(credential.id);
        if (!id)
          throw new Error(
            "CoreService did not return a credential identifier.",
          );
        submitted.definition.credential_ref = id;
        setSavedCredential(id);
        setAuth({ mode: "reference", reference: id, secret: "", envVar: "" });
      }
      if (!isCurrent()) return;
      const finalIssues = providerDefinitionIssues(submitted.definition);
      if (finalIssues.length) throw new Error(finalIssues.join("\n"));
      setPhase(editing ? "Saving provider…" : "Creating provider…");
      const signature = stableKey(submitted);
      if (providerAttempt.current.signature !== signature)
        providerAttempt.current = { signature, requestId: crypto.randomUUID() };
      const response = editing
        ? await api.mutate("patchProvider", {
            path: { provider_id: text(provider.id) },
            headers: expectedHeaders,
            body: {
              definition: submitted.definition,
              enabled: submitted.enabled,
            },
          })
        : await api.mutate("createProvider", {
            body: submitted,
            requestId: providerAttempt.current.requestId,
          });
      if (!isCurrent()) return;
      dialog?.onSuccess?.(record(response.data));
      closeDialog();
      notice(editing ? "Provider saved." : "Provider created.");
    } catch (error) {
      if (isCurrent()) {
        const message = error instanceof Error ? error.message : String(error);
        // Never echo a secret even if an unexpected backend error includes it.
        const safe = auth.secret
          ? message.split(auth.secret).join("[redacted]")
          : message;
        setError(
          error instanceof ServiceError &&
            error.code === "system_keyring_unavailable"
            ? "System keyring is unavailable. Restore it or choose an environment variable."
            : safe,
        );
      }
    } finally {
      inspection.current = null;
      pending.current = false;
      setBusy(false);
      setPhase("");
    }
  };
  return (
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget && !pending.current)
            closeDialog();
        }}
      >
        <section
          className="modal provider-create-dialog"
          ref={panel}
          role="dialog"
          aria-modal="true"
          aria-label={editing ? "Edit provider" : "Create provider"}
        >
          <header>
            <DialogTitle icon="plug">
              {dialog?.title || (editing ? "Edit provider" : "Create provider")}
            </DialogTitle>
            <IconButton
              icon="close"
              label="Close dialog"
              disabled={busy}
              onClick={closeDialog}
            />
          </header>
          <div className="modal-body">
            {records(provider?.diagnostics)
              .filter((item) => item.severity !== "info")
              .map((item, index) => (
                <p className="inline-notice" key={index}>
                  {text(item.message)}
                </p>
              ))}
            <fieldset
              disabled={busy || connectionChanged}
              className="provider-create-form"
            >
              {builtinId && !editing ? (
                <BuiltinProviderFields
                  value={body}
                  onChange={setBody}
                  integration={integration.row}
                >
                  {authentication}
                </BuiltinProviderFields>
              ) : (
                <ProviderCreateFields
                  value={body}
                  onChange={setBody}
                  editing={editing}
                  scopeMigration={
                    editing
                      ? {
                          disabled:
                            busy ||
                            connectionChanged ||
                            !connected ||
                            scopeDirty,
                          hint: scopeDirty
                            ? "Save your changes before changing scope."
                            : undefined,
                          onSelect: (target) => {
                            if (
                              pending.current ||
                              connectionChanged ||
                              !connected ||
                              scopeDirty
                            )
                              return;
                            openAction({
                              operation: "migrateProviderScope",
                              options: {
                                path: { provider_id: text(provider.id) },
                              },
                              initial: { write_scope: target },
                              onSuccess: dialog?.onSuccess,
                            });
                          },
                        }
                      : undefined
                  }
                >
                  {authentication}
                </ProviderCreateFields>
              )}
            </fieldset>
            {savedCredential && (
              <div className="provider-credential-saved" role="status">
                <p>
                  Credential saved. Closing this form keeps the credential.
                  Retry reuses the selected reference.
                </p>
                <code data-no-i18n>{savedCredential}</code>
              </div>
            )}
            {issues.length > 0 && (
              <div className="error-panel" role="alert">
                {issues.map((issue) => (
                  <p key={issue}>{issue}</p>
                ))}
              </div>
            )}
            {error && (
              <p className="error-panel" role="alert">
                {error}
              </p>
            )}
            {builtinId && integration.error && (
              <p className="error-panel" role="alert">
                {integration.error.message}
              </p>
            )}
          </div>
          <footer>
            {busy && phase === "Checking adapter…" && (
              <Button onClick={() => inspection.current?.abort()}>
                Cancel check
              </Button>
            )}
            <Button disabled={busy} onClick={closeDialog}>
              Close
            </Button>
            <Button
              primary
              disabled={
                busy ||
                connectionChanged ||
                (!!builtinId && (!integration.loaded || !!integration.error))
              }
              onClick={() => void save()}
            >
              {busy
                ? phase
                : editing
                  ? "Save provider"
                  : builtinId
                    ? "Connect provider"
                    : "Create provider"}
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
