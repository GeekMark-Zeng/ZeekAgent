import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { chooseDirectory } from "../../../../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { useClient } from "../../state/client-context";
import { record, text, versionHeaders } from "../../../../../packages/client-core/records";
import { Button, Field, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useModalFocus } from "../shared/use-modal-focus";
import {
  directoryLabel,
  type DirectoryStatus,
} from "./use-workspace-availability";
import "./workspace-directory.css";

export function WorkspaceDirectoryNotice({
  workspaceId,
  path,
  status,
  checking,
  onCheck,
}: {
  workspaceId: string;
  path: string;
  status?: DirectoryStatus;
  checking: boolean;
  onCheck: () => void;
}) {
  const { connected } = useClient();
  const [relink, setRelink] = useState(false);
  useEffect(() => {
    if (status === "available") setRelink(false);
  }, [status]);
  const t = useTranslation();
  if (!workspaceId || !connected || status === "available") return null;
  return (
    <Localized>
      <section
        className="workspace-directory-notice"
        aria-label="Workspace directory status"
        role="status"
      >
        <Glyph name={status ? "warning" : "clock"} size={18} />
        <div className="workspace-directory-copy">
          <strong>{t(directoryLabel(status))}</strong>
          {status && (
            <p>
              History and your draft are kept. Restore access or relink the
              directory to continue.
            </p>
          )}
          {path && (
            <span className="workspace-directory-path" data-no-i18n>
              {path}
            </span>
          )}
        </div>
        <div className="workspace-directory-actions">
          <Button
            icon="refresh"
            iconOnly={false}
            disabled={checking}
            onClick={onCheck}
          >
            Check again
          </Button>
          {status && (
            <Button
              icon="folder"
              iconOnly={false}
              onClick={() => setRelink(true)}
            >
              Relink directory
            </Button>
          )}
        </div>
      </section>
      {relink && (
        <RelinkWorkspace
          workspaceId={workspaceId}
          onClose={() => setRelink(false)}
          onComplete={onCheck}
        />
      )}
    </Localized>
  );
}

function RelinkWorkspace({
  workspaceId,
  onClose,
  onComplete,
}: {
  workspaceId: string;
  onClose: () => void;
  onComplete: () => void;
}) {
  const { api, connected, endpoint, notice } = useClient();
  const [workspace, setWorkspace] = useState<Record<string, unknown>>({});
  const [directory, setDirectory] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const panel = useRef<HTMLElement>(null);
  const revision = useRef(0);
  const submitting = useRef(false);
  const pending = useRef<
    { directory: string; version: unknown; requestId: string } | undefined
  >(undefined);
  useModalFocus(panel, () => {
    if (!busy) onClose();
  });
  useEffect(() => {
    const generation = ++revision.current;
    setWorkspace({});
    setDirectory("");
    setBusy(false);
    setError("");
    submitting.current = false;
    pending.current = undefined;
    void api
      .read("getWorkspace", { path: { workspace_id: workspaceId } }, true)
      .then((value) => {
        if (generation === revision.current) setWorkspace(record(value));
      })
      .catch((value) => {
        if (generation === revision.current) setError(String(value));
      });
    return () => {
      revision.current++;
    };
  }, [api, workspaceId, endpoint]);
  const browse = async () => {
    const generation = revision.current;
    try {
      const value = await chooseDirectory();
      if (value && generation === revision.current) setDirectory(value);
    } catch (value) {
      if (generation === revision.current) setError(String(value));
    }
  };
  const confirm = async () => {
    if (submitting.current || !connected || !workspace.id || !directory.trim())
      return;
    submitting.current = true;
    setBusy(true);
    setError("");
    const generation = revision.current;
    if (
      pending.current?.directory !== directory ||
      pending.current.version !== workspace.version
    )
      pending.current = {
        directory,
        version: workspace.version,
        requestId: crypto.randomUUID(),
      };
    try {
      const response = await api.mutate("reassociateWorkspace", {
        path: { workspace_id: workspaceId },
        headers: versionHeaders(workspace),
        body: { root_path: directory.trim() },
        requestId: pending.current.requestId,
      });
      if (generation !== revision.current) return;
      api.set(
        "getWorkspace",
        { path: { workspace_id: workspaceId } },
        response.data,
      );
      api.refresh();
      onComplete();
      onClose();
      notice("Workspace directory updated.");
    } catch (value) {
      if (generation !== revision.current) return;
      setError(value instanceof Error ? value.message : String(value));
      if (value instanceof ServiceError && value.detail.status === 412) {
        setWorkspace({});
        pending.current = undefined;
        try {
          const current = await api.read(
            "getWorkspace",
            { path: { workspace_id: workspaceId } },
            true,
          );
          if (generation === revision.current) setWorkspace(record(current));
        } catch (refreshError) {
          if (generation === revision.current) setError(String(refreshError));
        }
      }
    } finally {
      if (generation === revision.current) {
        submitting.current = false;
        setBusy(false);
      }
    }
  };
  return createPortal(
    <Localized>
      <div className="modal-backdrop">
        <section
          ref={panel}
          className="modal workspace-relink"
          role="dialog"
          aria-modal="true"
          aria-labelledby="workspace-relink-title"
        >
          <header className="modal-header">
            <h2 id="workspace-relink-title">Relink directory</h2>
            <IconButton
              icon="close"
              label="Close"
              disabled={busy}
              onClick={onClose}
            />
          </header>
          <div className="modal-body">
            <p>
              All sessions in this workspace will use the selected directory.
              History is retained; files are not moved or overwritten.
            </p>
            <Field label="Current directory">
              <div className="workspace-directory-path" data-no-i18n>
                {text(workspace.root_path)}
              </div>
            </Field>
            <Field label="New directory">
              <input
                aria-label="New directory"
                value={directory}
                onChange={(event) => {
                  setDirectory(event.target.value);
                  pending.current = undefined;
                }}
                disabled={busy}
                placeholder="Path on the CoreService host"
              />
            </Field>
            <Button
              icon="folder"
              iconOnly={false}
              disabled={busy}
              onClick={() => void browse()}
            >
              Browse folders
            </Button>
            {error && (
              <p className="error-panel" role="alert">
                {error}
              </p>
            )}
          </div>
          <footer className="modal-footer">
            <Button disabled={busy} onClick={onClose}>
              Cancel
            </Button>
            <Button
              primary
              disabled={
                busy || !workspace.id || !directory.trim() || !connected
              }
              onClick={() => void confirm()}
            >
              {busy ? "Updating directory…" : "Confirm directory"}
            </Button>
          </footer>
        </section>
      </div>
    </Localized>,
    document.body,
  );
}
