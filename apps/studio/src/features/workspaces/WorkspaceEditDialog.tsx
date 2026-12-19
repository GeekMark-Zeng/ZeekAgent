import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button, DialogTitle, Field, IconButton } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import { useModalFocus } from "../shared/use-modal-focus";

export function WorkspaceEditDialog() {
  const { api, dialog, closeDialog, connected } = useClient();
  const id = text(dialog?.options?.path?.workspace_id);
  const workspace = useQuery(
    "getWorkspace",
    { path: { workspace_id: id } },
    !!id,
  );
  const [base, setBase] = useState<RecordValue | null>(null);
  const [name, setName] = useState("");
  const [archived, setArchived] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, () => {
    if (!pending.current) closeDialog();
  });
  useEffect(() => {
    if (!base && workspace.row.id) {
      setBase(workspace.row);
      setName(text(record(dialog?.initial).name, text(workspace.row.name)));
      setArchived(
        typeof record(dialog?.initial).archived === "boolean"
          ? !!record(dialog?.initial).archived
          : !!workspace.row.archived,
      );
    }
  }, [base, workspace.row, dialog?.initial]);
  const save = async () => {
    if (!base || pending.current || !name.trim()) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const body = {
        ...(name.trim() !== base.name ? { name: name.trim() } : {}),
        ...(archived !== !!base.archived ? { archived } : {}),
      };
      if (!Object.keys(body).length) {
        closeDialog();
        return;
      }
      const response = await api.mutate("patchWorkspace", {
        path: { workspace_id: id },
        headers: versionHeaders(base),
        body,
      });
      api.set("getWorkspace", { path: { workspace_id: id } }, response.data);
      dialog?.onSuccess?.(record(response.data));
      closeDialog();
    } catch (error) {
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
          className="modal workspace-edit-dialog"
          role="dialog"
          aria-modal="true"
          aria-label="Edit workspace"
        >
          <header>
            <DialogTitle icon="folder">Edit workspace</DialogTitle>
            <IconButton
              icon="close"
              label="Close dialog"
              disabled={busy}
              onClick={closeDialog}
            />
          </header>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <div className="modal-body">
              {error || workspace.error ? (
                <p className="error-panel" role="alert">
                  {error || workspace.error?.message}
                </p>
              ) : null}
              {!base ? (
                <p role="status">Loading workspace…</p>
              ) : (
                <>
                  <Field label="Name">
                    <input
                      value={name}
                      required
                      disabled={busy}
                      onChange={(event) => setName(event.target.value)}
                    />
                  </Field>
                  <Field label="Project folder">
                    <p className="workspace-edit-path" data-no-i18n>
                      {text(base.root_path)}
                    </p>
                  </Field>
                  <label className="workspace-archive-toggle">
                    <input
                      type="checkbox"
                      checked={archived}
                      disabled={busy}
                      onChange={(event) => setArchived(event.target.checked)}
                    />
                    <span>
                      <strong>Archived workspace</strong>
                      <span>
                        Hide this workspace from active projects. Existing runs
                        continue.
                      </span>
                    </span>
                  </label>
                </>
              )}
            </div>
            <footer>
              <Button type="button" disabled={busy} onClick={closeDialog}>
                Cancel
              </Button>
              <Button
                type="submit"
                primary
                disabled={!base || busy || !connected || !name.trim()}
              >
                {busy ? "Saving…" : "Save changes"}
              </Button>
            </footer>
          </form>
        </section>
      </div>
    </Localized>
  );
}
