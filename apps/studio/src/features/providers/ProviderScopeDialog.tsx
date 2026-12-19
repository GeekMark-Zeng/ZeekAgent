import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { Button, Field, IconButton } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { useModalFocus } from "../shared/use-modal-focus";
import { scopeBlocker } from "../../../../../packages/client-core/providers/provider-scope-labels";
import {
  savedScopeAttempt,
  storeScopeAttempt,
  type ScopeMigrationAttempt,
} from "./provider-scope-attempt";

export function ProviderScopeDialog() {
  const {
    dialog,
    api,
    endpoint,
    connected,
    workspaceId,
    selectWorkspace,
    closeDialog,
    notice,
  } = useClient();
  const t = useTranslation();
  const id = text(dialog?.options?.path?.provider_id);
  const [origin] = useState(endpoint);
  const provider = useQuery(
    "getProvider",
    { path: { provider_id: id } },
    endpoint === origin,
  );
  const workspaces = useQuery("listWorkspaces", {}, endpoint === origin);
  const [saved] = useState(() => savedScopeAttempt(origin, id));
  const attempt = useRef<ScopeMigrationAttempt | null>(saved);
  const [requestedScope] = useState(() =>
    record(record(dialog?.initial).write_scope),
  );
  const [selected, setSelected] = useState(
    text(requestedScope.workspace_id) || workspaceId,
  );
  const [plan, setPlan] = useState<RecordValue | null>(saved?.preview || null);
  const planHeaders = useRef<Record<string, string>>(saved?.headers || {});
  const [consent, setConsent] = useState(saved?.body.copy_credentials === true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);
  const connection = useRef({ api, endpoint, connected });
  connection.current = { api, endpoint, connected };
  const current = () =>
    connection.current.api === api &&
    connection.current.endpoint === origin &&
    connection.current.connected;
  const available = connected && endpoint === origin;
  const savedTarget = record(attempt.current?.body.write_scope);
  const targetProject = attempt.current
    ? savedTarget.scope === "workspace"
    : requestedScope.scope === "workspace"
      ? true
      : requestedScope.scope === "user"
        ? false
        : record(provider.row.source).scope !== "workspace_zeek";
  const projects = workspaces.rows.filter(
    (row) => !row.archived && !row.deleted_at,
  );
  const project =
    text(savedTarget.workspace_id) || selected || text(projects[0]?.id);
  const target = targetProject
    ? { scope: "workspace", workspace_id: project }
    : { scope: "user" };
  const frozen = !!attempt.current;
  const close = () => {
    if (!pending.current) closeDialog();
  };
  const modal = useRef<HTMLElement>(null);
  useModalFocus(modal, close);
  const destination = (value: string) => {
    setSelected(value);
    setPlan(null);
    setConsent(false);
    setError("");
  };
  const preview = async () => {
    if (pending.current || !available || frozen || !provider.row.id) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setPlan(null);
    setConsent(false);
    const headers = versionHeaders(provider.row);
    try {
      const response = await request("previewProviderScopeMigration", {
        path: { provider_id: id },
        headers,
        body: { write_scope: target },
      });
      if (!current()) return;
      planHeaders.current = headers;
      setPlan(record(response.data));
    } catch (failure) {
      if (current())
        setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const move = async () => {
    if (pending.current || !available || !plan) return;
    if (
      !attempt.current &&
      ((Array.isArray(plan.blockers) && plan.blockers.length > 0) ||
        (Array.isArray(plan.credential_copies) &&
          plan.credential_copies.length > 0 &&
          !consent))
    )
      return;
    attempt.current ??= {
      requestId: crypto.randomUUID(),
      headers: planHeaders.current,
      body: {
        write_scope: record(plan.target_scope),
        preview_digest: text(plan.digest),
        copy_credentials: consent,
      },
      preview: plan,
      providerName: text(record(provider.row.definition).name),
    };
    storeScopeAttempt(origin, id, attempt.current);
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const response = await request("migrateProviderScope", {
        path: { provider_id: id },
        requestId: attempt.current.requestId,
        headers: attempt.current.headers,
        body: attempt.current.body,
      });
      if (!current()) return;
      const result = record(response.data);
      const moved = record(result.provider);
      storeScopeAttempt(origin, id, null);
      attempt.current = null;
      api.set("getProvider", { path: { provider_id: text(moved.id) } }, moved);
      api.invalidate("getProvider", { path: { provider_id: id } });
      for (const operation of [
        "listProviders",
        "getServiceSettings",
        "getWorkspaceConfiguration",
        "getSession",
        "listSessions",
      ] as const)
        api.invalidateOperation(operation);
      const targetWorkspace = text(record(moved.source).scope_id);
      if (targetWorkspace) selectWorkspace(targetWorkspace);
      dialog?.onSuccess?.(moved);
      notice("Provider scope migrated.");
      closeDialog();
    } catch (failure) {
      if (!current()) return;
      setError(failure instanceof Error ? failure.message : String(failure));
      if (
        failure instanceof ServiceError &&
        [400, 403, 404, 409, 412, 422, 428].includes(
          failure.detail.status || 0,
        ) &&
        !record(record(failure.detail.details).service).operation_id
      ) {
        attempt.current = null;
        storeScopeAttempt(origin, id, null);
        setPlan(null);
        setConsent(false);
        api.refresh("getProvider");
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const blockers = Array.isArray(plan?.blockers)
    ? plan.blockers.map(String)
    : [];
  const copies = Array.isArray(plan?.credential_copies)
    ? plan.credential_copies.map(String)
    : [];
  const sessions = Array.isArray(plan?.session_ids)
    ? plan.session_ids.map(String)
    : [];
  const paths = Array.isArray(plan?.configuration_paths)
    ? plan.configuration_paths.map(String)
    : [];
  return (
    <Localized>
      <div className="modal-backdrop">
        <section
          ref={modal}
          className="modal provider-scope-dialog"
          role="dialog"
          aria-modal="true"
          aria-label="Change provider scope"
          aria-busy={busy}
        >
          <header>
            <h2>Change provider scope</h2>
            <IconButton
              label="Close dialog"
              icon="close"
              onClick={close}
              disabled={busy}
            />
          </header>
          <div className="modal-body settings-content-stack">
            <strong data-no-i18n>
              {text(record(provider.row.definition).name) ||
                saved?.providerName ||
                id}
            </strong>
            <p className="muted">
              Move the provider configuration and update eligible model
              references. Existing task history is retained.
            </p>
            {!available && (
              <p role="alert">
                The service connection changed. Reopen this form before
                continuing.
              </p>
            )}
            {provider.error && !frozen && (
              <p role="alert">{provider.error.message}</p>
            )}
            {error && (
              <p className="error-panel" role="alert">
                {error}
              </p>
            )}
            {!provider.loaded && !frozen && (
              <p role="status">Loading provider…</p>
            )}
            <Field label="Destination scope">
              <p>{targetProject ? "Project level" : "User level"}</p>
            </Field>
            {targetProject && (
              <Field label="Destination project">
                <MenuSelect
                  label="Destination project"
                  icon="folder"
                  value={project}
                  onChange={destination}
                  disabled={busy || frozen}
                  panelWidth="trigger"
                  searchLabel="Search workspaces"
                  options={projects.map((row) => ({
                    value: text(row.id),
                    label: text(row.name),
                  }))}
                />
              </Field>
            )}
            {workspaces.error && targetProject && (
              <p role="alert">{workspaces.error.message}</p>
            )}
            {plan && (
              <section className="settings-section-card">
                <h3>Migration preview</h3>
                {blockers.length ? (
                  <>
                    <p>
                      Resolve these dependencies before moving the provider.
                    </p>
                    <ul>
                      {blockers.map((item) => {
                        const reason = scopeBlocker(item);
                        return (
                          <li key={item}>
                            {t(reason.label)}
                            {reason.detail && (
                              <code data-no-i18n>{reason.detail}</code>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  </>
                ) : (
                  <p>The preview found no blocking dependencies.</p>
                )}
                <dl className="settings-summary-grid">
                  <div>
                    <dt>Session references to update</dt>
                    <dd>{sessions.length}</dd>
                  </div>
                  <div>
                    <dt>Credential copies</dt>
                    <dd>{copies.length}</dd>
                  </div>
                </dl>
                <details>
                  <summary>Affected configuration files</summary>
                  <ul>
                    {paths.map((path) => (
                      <li key={path} data-no-i18n>
                        {path}
                      </li>
                    ))}
                  </ul>
                </details>
                {copies.length > 0 && (
                  <>
                    <p>
                      Credential copies use the destination scope. Original
                      credentials are retained for existing references; secret
                      values are never displayed.
                    </p>
                    <details>
                      <summary>Credentials to copy</summary>
                      <ul>
                        {copies.map((credential) => (
                          <li key={credential} data-no-i18n>
                            {credential}
                          </li>
                        ))}
                      </ul>
                    </details>
                    <label className="provider-scope-consent">
                      <input
                        type="checkbox"
                        checked={consent}
                        disabled={busy || frozen}
                        onChange={(event) => setConsent(event.target.checked)}
                      />
                      {t(
                        "Copy the listed credentials to the destination scope",
                      )}
                    </label>
                  </>
                )}
              </section>
            )}
            {frozen && (
              <p className="muted">
                This request is saved. Retry continues the same migration
                without repeating completed changes.
              </p>
            )}
          </div>
          <footer>
            <Button onClick={close} disabled={busy}>
              Close
            </Button>
            <Button
              icon="search"
              iconOnly={false}
              onClick={() => void preview()}
              disabled={
                !available ||
                busy ||
                frozen ||
                !provider.row.id ||
                (targetProject &&
                  (!project || !workspaces.loaded || !!workspaces.error))
              }
            >
              Preview migration
            </Button>
            <Button
              primary
              icon="sync"
              iconOnly={false}
              onClick={() => void move()}
              disabled={
                !available ||
                busy ||
                !plan ||
                (!frozen &&
                  (blockers.length > 0 || (copies.length > 0 && !consent)))
              }
            >
              {busy
                ? "Working…"
                : frozen
                  ? "Retry migration"
                  : "Migrate provider"}
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
