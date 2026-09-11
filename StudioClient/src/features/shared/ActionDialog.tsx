import { useMemo, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import {
  defaultValue,
  getOperation,
  humanize,
  validateBody,
} from "../../contracts/schema-tools";
import { record, text } from "../../state/records";
import { Button, Field, IconButton } from "../../ui";
import { SchemaFields } from "./SchemaFields";
import { DataView } from "./DataView";
import { Localized } from "../../i18n";
import { ServiceError } from "../../bridge/protocol";
import { chooseDirectory, uploadFile, downloadFile } from "../../bridge/channel-client";

export function ActionDialog() {
  const { dialog } = useClient();
  return dialog ? (
    <ActionForm key={`${dialog.operation}:${JSON.stringify(dialog.options)}`} />
  ) : null;
}
function ActionForm() {
  const { dialog: active, closeDialog, api, notice } = useClient();
  const dialog = active!;
  const spec = getOperation(dialog.operation);
  const [body, setBody] = useState<unknown>(
    () =>
      dialog.initial ??
      dialog.options?.body ??
      (spec.body ? defaultValue(spec.body) : undefined),
  );
  const [path, setPath] = useState(dialog.options?.path || {});
  const [query, setQuery] = useState(dialog.options?.query || {});
  const [headers, setHeaders] = useState(dialog.options?.headers || {});
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<unknown>();
  const [error, setError] = useState<Error | null>(null);
  const [issues, setIssues] = useState<string[]>([]);
  const panel = useRef<HTMLElement>(null);
  const signature = JSON.stringify({ body, path, query, headers });
  const requestId = useMemo(() => crypto.randomUUID(), [signature]);
  const execute = async () => {
    setError(null);
    const invalid = [...(panel.current?.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea") || [])].find(input => !input.checkValidity());
    if (invalid) { invalid.reportValidity(); return; }
    const issues = spec.id === "uploadArtifact" ? [] : validateBody(spec.id, body);
    setIssues(issues);
    if (issues.length) return;
    setBusy(true);
    try {
      if (spec.id === "getArtifactContent") {
        const result = await downloadFile(path.artifact_id, "artifact");
        setResult(result);
        return;
      }
      const response =
        spec.id === "uploadArtifact"
          ? await uploadFile(
              text(record(body).purpose, "message") as "message",
              text(record(body).session_id) || undefined,
            )
          : await api.mutate(spec.id, {
              path,
              query,
              headers,
              body,
              requestId,
            });
      setResult(response.data);
      dialog.onSuccess?.(record(response.data));
      notice(spec.method === "GET" ? "Loaded." : "Operation accepted.");
    } catch (error) {
      setError(error instanceof Error ? error : new Error(String(error)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget && !busy) closeDialog();
        }}
      >
        <section
          ref={panel}
          className="modal large"
          role="dialog"
          aria-modal="true"
          aria-label={dialog.title || spec.summary}
        >
          <header>
            <div>
              <h2>{dialog.title || spec.summary}</h2>
              <p>{spec.description}</p>
            </div>
            <IconButton
              icon="close"
              label="Close dialog"
              onClick={closeDialog}
            />
          </header>
          <div className="modal-body">
            {result === undefined ? (
              <>
                <div className="form-grid">
                  {spec.parameters
                    .filter((p) => p.in === "path")
                    .map((parameter) => (
                      <Field
                        key={parameter.name}
                        label={humanize(parameter.name)}
                      >
                        <input
                          value={String(
                            (parameter.in === "path" ? path : query)[
                              parameter.name
                            ] ?? "",
                          )}
                          required={parameter.required}
                          onChange={(e) => {
                            const value = e.target.value;
                            if (parameter.in === "path")
                              setPath((current) => ({
                                ...current,
                                [parameter.name]: value,
                              }));
                            else
                              setQuery((current) => ({
                                ...current,
                                [parameter.name]: value,
                              }));
                          }}
                        />
                      </Field>
                    ))}
                </div>
                {spec.parameters.some(parameter=>parameter.in==="query") && <SchemaFields
                  label="Filters"
                  schema={{type:"object",properties:Object.fromEntries(spec.parameters.filter(parameter=>parameter.in==="query").map(parameter=>[parameter.name,parameter.schema])),required:spec.parameters.filter(parameter=>parameter.in==="query"&&parameter.required).map(parameter=>parameter.name)}}
                  value={query} onChange={value=>setQuery(record(value))}/>}
                {spec.parameters.some(parameter=>parameter.name==="Range")&&<Field label="Byte range"><input value={headers.Range||""} placeholder="bytes=0-65535" onChange={event=>setHeaders(event.target.value?{...headers,Range:event.target.value}:Object.fromEntries(Object.entries(headers).filter(([name])=>name!=="Range")))}/></Field>}
                {spec.parameters.some((p) => p.name === "If-Match") && (
                  <Field label="Current version">
                    <input
                      value={headers["If-Match"] || ""}
                      placeholder={'"1"'}
                      onChange={(e) =>
                        setHeaders({ ...headers, "If-Match": e.target.value })
                      }
                    />
                  </Field>
                )}
                {spec.body && spec.id !== "uploadArtifact" && (
                  <SchemaFields
                    schema={spec.body}
                    value={body}
                    onChange={setBody}
                    sensitive={spec.id === "createCredential"}
                  />
                )}
                {spec.id === "createWorkspace" && (
                  <Button
                    icon="folder"
                    onClick={() =>
                      void chooseDirectory()
                        .then((root) => {
                          if (root)
                            setBody({ ...record(body), root_path: root });
                        })
                        .catch((error) => notice(error.message))
                    }
                  >
                    Choose directory
                  </Button>
                )}
                {issues.length > 0 && (
                  <div className="error-panel" role="alert">
                    {issues.map((issue) => (
                      <p key={issue}>{issue}</p>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <DataView value={result} />
            )}
            {error && (
              <div className="error-panel" role="alert">
                <strong>{error.message}</strong>
                {error instanceof ServiceError && (
                  <details>
                    <summary>Request details</summary>
                    <DataView value={error.detail} />
                  </details>
                )}
              </div>
            )}
          </div>
          <footer>
            <Button onClick={closeDialog}>Close</Button>
            {result === undefined ? (
              <Button primary disabled={busy} onClick={() => void execute()}>
                {busy ? "Working…" : spec.method === "GET" ? "Load" : "Confirm"}
              </Button>
            ) : (
              <Button onClick={() => setResult(undefined)}>Back</Button>
            )}
          </footer>
        </section>
      </div>
    </Localized>
  );
}
