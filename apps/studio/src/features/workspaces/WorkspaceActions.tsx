import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { captureConnection } from "../../../../../packages/client-core/service-scope";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { IconButton } from "../../../../../packages/design-system/ui";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MenuSelect } from "../shared/MenuSelect";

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
  const t = useTranslation();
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
    const ownsConnection = captureConnection(client);
    const archived = !workspace.archived;
    try {
      const fresh = record(
        await client.api.read("getWorkspace", { path }, true),
      );
      if (!ownsConnection(latest.current) || !latest.current.connected) return;
      const response = await client.api.mutate("patchWorkspace", {
        path,
        headers: versionHeaders(fresh),
        body: { archived },
      });
      if (!ownsConnection(latest.current)) return;
      client.api.set("getWorkspace", { path }, response.data);
      onArchived?.();
      client.notice(
        archived
          ? "Workspace archived. Existing runs continue."
          : "Workspace restored.",
      );
    } catch (error) {
      if (ownsConnection(latest.current)) {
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
        icon="newSession"
        label="New session in workspace"
        disabled={unavailable || !!workspace.archived || !!workspace.deleted_at}
        onClick={() => client.startSessionDraft(path.workspace_id)}
      />
      <IconButton
        icon={workspace.archived ? "unarchive" : "archive"}
        label={workspace.archived ? "Restore workspace" : "Archive workspace"}
        disabled={unavailable}
        onClick={() => void archive()}
      />
      <MenuSelect
        label="More workspace actions"
        value=""
        icon="more"
        variant="action"
        showHeading={false}
        className="menu-icon-trigger icon-button"
        panelWidth={220}
        options={[
          { value: "rename", label: t("Rename workspace"), icon: "edit" },
          { value: "delete", label: t("Delete workspace"), icon: "trash" },
        ]}
        disabled={unavailable}
        onChange={(action) =>
          client.openAction({
            operation:
              action === "rename" ? "patchWorkspace" : "deleteWorkspace",
            options: { path },
          })
        }
      />
    </div>
  );
}
