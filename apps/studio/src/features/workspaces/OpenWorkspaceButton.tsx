import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, IconButton } from "../../../../../packages/design-system/ui";
import { openWorkspace } from "./open-workspace";

export function OpenWorkspaceButton({
  compact = false,
  primary = false,
  onSelected,
  onBusyChange,
}: {
  compact?: boolean;
  primary?: boolean;
  onSelected?: (workspace: RecordValue) => void;
  onBusyChange?: (busy: boolean) => void;
}) {
  const client = useClient();
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const pending = useRef(false);
  useEffect(() => {
    generation.current++;
    return () => {
      generation.current++;
    };
  }, [client.api, client.endpoint, client.connected, client.serviceConnection]);
  const open = async () => {
    if (pending.current || !client.connected) return;
    pending.current = true;
    setBusy(true);
    onBusyChange?.(true);
    const started = generation.current;
    const isCurrent = () => started === generation.current;
    try {
      const workspace = await openWorkspace(client.api, isCurrent);
      if (!workspace || !isCurrent()) return;
      const id = text(workspace.id);
      if (!id)
        throw new Error("CoreService did not return a workspace identifier.");
      client.api.set("getWorkspace", { path: { workspace_id: id } }, workspace);
      if (onSelected) onSelected(workspace);
      else {
        client.selectWorkspace(id);
        client.selectSession("");
      }
      client.notice("Workspace opened.");
    } catch (error) {
      if (isCurrent())
        client.notice(error instanceof Error ? error.message : String(error));
    } finally {
      pending.current = false;
      setBusy(false);
      onBusyChange?.(false);
    }
  };
  const label = busy ? "Opening folder…" : "Open folder";
  return compact ? (
    <IconButton
      icon="folder"
      label={label}
      disabled={busy || !client.connected}
      onClick={() => void open()}
    />
  ) : (
    <Button
      icon="folder"
      primary={primary}
      iconOnly={false}
      disabled={busy || !client.connected}
      onClick={() => void open()}
    >
      {label}
    </Button>
  );
}
