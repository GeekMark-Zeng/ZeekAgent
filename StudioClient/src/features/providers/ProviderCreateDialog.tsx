import { useEffect, useMemo, useRef, useState } from "react";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { record, stableKey, text, type RecordValue } from "../../state/records";
import { validateBody } from "../../contracts/schema-tools";
import { ServiceError } from "../../bridge/protocol";
import { Button, IconButton } from "../../ui";
import { useModalFocus } from "../shared/use-modal-focus";
import {
  ProviderAuthentication,
  type ProviderAuthDraft,
} from "./ProviderAuthentication";
import { ProviderCreateFields } from "./ProviderCreateFields";
import { providerDefinitionIssues } from "./provider-definition";

export function ProviderCreateDialog() {
  const {
    api,
    dialog,
    workspaceId,
    closeDialog,
    notice,
    endpoint,
    connected,
    serviceConnection,
  } = useClient();
  const initial = record(dialog?.initial ?? dialog?.options?.body);
  const [body, setBody] = useState<RecordValue>(() => ({
    ...initial,
    definition: {
      name: "",
      protocol: "openai_responses",
      base_url: "https://api.openai.com/v1",
      model_profiles: [],
      ...record(initial.definition),
    },
    write_scope:
      initial.write_scope ??
      (workspaceId
        ? { scope: "workspace", workspace_id: workspaceId }
        : { scope: "user" }),
    enabled: initial.enabled ?? true,
  }));
  const [auth, setAuth] = useState<ProviderAuthDraft>(() => ({
    mode: text(record(initial.definition).credential_ref) ? "reference" : "key",
    secret: "",
    envVar: "",
    reference: text(record(initial.definition).credential_ref),
  }));
  const [savedCredential, setSavedCredential] = useState("");
  const [busy, setBusy] = useState(false);
  const [connectionChanged, setConnectionChanged] = useState(false);
  const [phase, setPhase] = useState("");
  const [error, setError] = useState("");
  const [issues, setIssues] = useState<string[]>([]);
  const panel = useRef<HTMLElement>(null);
  const pending = useRef(false);
  const generation = useRef(0);
  const providerAttempt = useRef({ signature: "", requestId: "" });
  const scopeKey = stableKey(body.write_scope);
  const credentialRequestId = useMemo(
    () => crypto.randomUUID(),
    [auth, scopeKey],
  );
  useEffect(() => {
    generation.current++;
    if (pending.current) {
      setConnectionChanged(true);
      setError(
        "The service connection changed. Reopen this form before continuing.",
      );
    }
    return () => {
      generation.current++;
    };
  }, [api, endpoint, connected, serviceConnection]);
  useModalFocus(panel, () => {
    if (!pending.current) closeDialog();
  });

  const save = async () => {
    if (pending.current || connectionChanged) return;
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
    const submitted = {
      ...body,
      definition: {
        ...record(body.definition),
        credential_ref:
          auth.mode === "reference" ? auth.reference.trim() : null,
      },
    };
    const credentialBody =
      auth.mode === "key"
        ? {
            source: "system_keyring",
            kind: "provider_api_key",
            write_scope: body.write_scope,
            secret: auth.secret,
          }
        : auth.mode === "env"
          ? {
              source: "env",
              kind: "provider_api_key",
              write_scope: body.write_scope,
              env_var: auth.envVar,
            }
          : null;
    const errors = [
      ...validateBody("createProvider", submitted),
      ...providerDefinitionIssues(submitted.definition),
      ...(credentialBody
        ? validateBody("createCredential", credentialBody)
        : []),
    ];
    setIssues(errors);
    if (errors.length) return;
    pending.current = true;
    setBusy(true);
    const started = generation.current;
    const isCurrent = () => started === generation.current;
    try {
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
      setPhase("Creating provider…");
      const signature = stableKey(submitted);
      if (providerAttempt.current.signature !== signature)
        providerAttempt.current = { signature, requestId: crypto.randomUUID() };
      const response = await api.mutate("createProvider", {
        body: submitted,
        requestId: providerAttempt.current.requestId,
      });
      if (!isCurrent()) return;
      dialog?.onSuccess?.(record(response.data));
      closeDialog();
      notice("Provider created.");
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
          aria-label="Create provider"
        >
          <header>
            <h2>{dialog?.title || "Create provider"}</h2>
            <IconButton
              icon="close"
              label="Close dialog"
              disabled={busy}
              onClick={closeDialog}
            />
          </header>
          <div className="modal-body">
            <fieldset
              disabled={busy || connectionChanged}
              className="provider-create-form"
            >
              <ProviderCreateFields value={body} onChange={setBody}>
                <ProviderAuthentication value={auth} onChange={setAuth} />
              </ProviderCreateFields>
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
          </div>
          <footer>
            <Button disabled={busy} onClick={closeDialog}>
              Close
            </Button>
            <Button
              primary
              disabled={busy || connectionChanged}
              onClick={() => void save()}
            >
              {busy ? phase : "Create provider"}
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
