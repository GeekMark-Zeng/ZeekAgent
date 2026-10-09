import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { IconButton } from "../../ui";

export function WorkspaceActions({
  workspace,
  className = "actions",
  disabled = false,
  onPendingChange,
  onArchived,
  onError,
}: {
  workspace: RecordValue;
  className?: string;
  disabled?: boolean;
  onPendingChange?: (pending: boolean) => void;
  onArchived?: () => void;
  onError?: (message: string) => void;
}) {
  const client = useClient();
  const latest = useRef(client);
  latest.current = client;
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const path = { workspace_id: text(workspace.id) };
  const unavailable =
    disabled || pending || !client.connected || !path.workspace_id;
  const archive = async () => {
    if (unavailable || inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    onPendingChange?.(true);
    onError?.("");
    const endpoint = client.endpoint;
    const archived = !workspace.archived;
    try {
      const fresh = record(
        await client.api.read("getWorkspace", { path }, true),
      );
      if (latest.current.endpoint !== endpoint || !latest.current.connected)
        return;
      const response = await client.api.mutate("patchWorkspace", {
        path,
        headers: versionHeaders(fresh),
        body: { archived },
      });
      if (latest.current.endpoint !== endpoint) return;
      client.api.set("getWorkspace", { path }, response.data);
      onArchived?.();
      client.notice(
        archived
          ? "Workspace archived. Existing runs continue."
          : "Workspace restored.",
      );
    } catch (error) {
      if (latest.current.endpoint === endpoint) {
        const message = error instanceof Error ? error.message : String(error);
        if (onError) onError(message);
        else client.notice(message);
      }
    } finally {
      inFlight.current = false;
      setPending(false);
      onPendingChange?.(false);
    }
  };
  return (
    <div className={className} aria-busy={pending}>
      <IconButton
        icon="edit"
        label="Rename workspace"
        disabled={unavailable}
        onClick={() =>
          client.openAction({ operation: "patchWorkspace", options: { path } })
        }
      />
      <IconButton
        icon={workspace.archived ? "unarchive" : "archive"}
        label={workspace.archived ? "Restore workspace" : "Archive workspace"}
        disabled={unavailable}
        onClick={() => void archive()}
      />
      <IconButton
        icon="trash"
        label="Delete workspace"
        disabled={unavailable}
        onClick={() =>
          client.openAction({ operation: "deleteWorkspace", options: { path } })
        }
      />
    </div>
  );
}
