import { useEffect, useRef, useState, type RefObject } from "react";
import { useClient } from "../../state/client-context";
import {
  nameOf,
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import {
  directoryLabel,
  useWorkspaceAvailability,
} from "../workspaces/use-workspace-availability";

export function ComposerWorkspace({
  session,
  disabled,
  triggerRef,
  onDraftChange,
  onSelected,
  onBusyChange,
}: {
  session: RecordValue;
  disabled: boolean;
  triggerRef: RefObject<HTMLButtonElement | null>;
  onDraftChange?: (value: RecordValue) => void;
  onSelected?: (id: string) => void;
  onBusyChange: (busy: boolean) => void;
}) {
  const { api, endpoint, connected } = useClient();
  const t = useTranslation();
  const [rows, setRows] = useState<RecordValue[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [openingFolder, setOpeningFolder] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const pending = useRef(false);
  const { availability, refreshAvailability } = useWorkspaceAvailability(rows);
  useEffect(() => {
    generation.current++;
    return () => {
      generation.current++;
    };
  }, [api, endpoint, connected, session.id]);
  const load = async () => {
    const started = generation.current;
    setLoading(true);
    setError("");
    refreshAvailability();
    try {
      const found = await api.list("listWorkspaces", {
        query: { archived: false },
      });
      if (started === generation.current) setRows(found);
    } catch (failure) {
      if (started === generation.current)
        setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      if (started === generation.current) setLoading(false);
    }
  };
  const select = async (workspace: RecordValue) => {
    if (disabled || !connected || pending.current) return;
    pending.current = true;
    setBusy(true);
    onBusyChange(true);
    setError("");
    const started = generation.current;
    const id = text(workspace.id);
    try {
      if (workspace.archived || workspace.deleted_at)
        throw new Error(t("Choose an active workspace."));
      const state = record(
        await api.read(
          "getWorkspaceAvailability",
          { path: { workspace_id: id } },
          true,
        ),
      );
      if (started !== generation.current) return;
      if (state.status !== "available")
        throw new Error(
          t(
            "The selected workspace directory is unavailable. Open an accessible folder.",
          ),
        );
      if (!session.id && onDraftChange) {
        onDraftChange({ ...session, workspace_id: id });
      } else {
        const path = { session_id: text(session.id) };
        const snapshot = api.snapshot(api.key("getSession", { path }));
        const cached = record(snapshot.data);
        const base =
          cached.id === session.id &&
          number(cached.version) >= number(session.version)
            ? cached
            : session;
        const response = await api.mutate("patchSession", {
          path,
          headers: versionHeaders(
            base,
            base === cached ? snapshot.response?.headers.etag : undefined,
          ),
          body: { workspace_id: id },
        });
        if (started !== generation.current) return;
        const latest = record(
          api.snapshot(api.key("getSession", { path })).data,
        );
        if (number(record(response.data).version) >= number(latest.version))
          api.set("getSession", { path }, response.data);
      }
      if (started === generation.current) onSelected?.(id);
    } catch (failure) {
      if (started === generation.current) {
        setError(failure instanceof Error ? failure.message : String(failure));
        if (session.id) api.refresh("getSession");
      }
    } finally {
      pending.current = false;
      if (started === generation.current) setBusy(false);
      onBusyChange(false);
    }
  };
  return (
    <div className="composer-workspace-entry">
      <MenuSelect
        label="Select workspace"
        className="composer-workspace-picker"
        value=""
        icon="folder"
        searchLabel="Search workspaces"
        triggerRef={triggerRef}
        disabled={disabled || busy || !connected}
        busy={loading || busy}
        closeOnWindowBlur={!openingFolder}
        onOpen={() => void load()}
        onChange={(id) => {
          const workspace = rows.find((row) => row.id === id);
          if (workspace) void select(workspace);
        }}
        options={rows
          .filter((row) => !row.archived && !row.deleted_at)
          .map((row) => ({
            value: text(row.id),
            label: nameOf(row),
            description: text(row.root_path),
            icon: "folder",
            disabled: availability[text(row.id)] !== "available",
            group:
              availability[text(row.id)] === "available"
                ? undefined
                : t(directoryLabel(availability[text(row.id)])),
          }))}
        footer={
          <OpenWorkspaceButton
            onSelected={(workspace) => void select(workspace)}
            onBusyChange={setOpeningFolder}
          />
        }
      />
      {error && (
        <p role="alert" className="error-text">
          {error}
        </p>
      )}
    </div>
  );
}
