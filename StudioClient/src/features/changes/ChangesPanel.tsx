import { useId, useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text, type RecordValue } from "../../state/records";
import { Badge, Button, Glyph, IconButton } from "../../ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { useCheckpointDetails } from "../shared/use-checkpoint-details";
import { ChangedFileTree } from "./ChangedFileTree";
import { useWorkspaceFileEvents } from "./use-workspace-file-events";
import { FileChangeDetails } from "./FileChangeDetails";
import { WorkingCopyNotice } from "./WorkingCopyNotice";
import {
  changeFileKey,
  useChangeOverview,
  type ChangeSource,
  type DeliveryChange,
} from "./use-change-overview";
import "./changes-panel.css";

const groups = [
  { area: "conflicted", label: "Conflicts" },
  { area: "staged", label: "Staged" },
  { area: "unstaged", label: "Unstaged" },
  { area: "untracked", label: "Untracked" },
];

export function ChangesPanel({
  session,
  delivery,
  onDeliveryChange,
}: {
  session: RecordValue;
  delivery?: DeliveryChange;
  onDeliveryChange?: (change: DeliveryChange | undefined) => void;
}) {
  const t = useTranslation();
  const context = useClient();
  const visible = usePanelVisible();
  const id = useId();
  const [browsingSource, setBrowsingSource] = useState<ChangeSource>("git");
  const source = delivery ? "agent" : browsingSource;
  const latestTask = source === "agent" && !delivery;
  const selectSource = (value: ChangeSource) => {
    setBrowsingSource(value);
    if (delivery) onDeliveryChange?.(undefined);
  };
  const [selection, setSelection] = useState("");
  const [deliveryRefresh, setDeliveryRefresh] = useState(0);
  const workspace =
    text(session.workspace_id) || (!session.id ? context.workspaceId : "");
  const observation = useWorkspaceFileEvents(workspace);
  const identifier =
    delivery?.runId ?? (source === "git" ? workspace : text(session.id));
  const overview = useChangeOverview(
    source,
    delivery ? "" : identifier,
    source !== "git" || observation.ready,
  );
  const copyId = text(session.working_copy_id);
  const copy = useQuery(
    "getWorkingCopy",
    { path: { copy_id: copyId } },
    latestTask && !!copyId && visible,
  );
  const checkpoint = delivery?.checkpointId ? delivery : undefined;
  const inventory = useCheckpointDetails(
    checkpoint,
    checkpoint && checkpoint.files.length < checkpoint.pathCount
      ? "paths"
      : undefined,
  );
  const files =
    inventory.data?.paths.map((path) => ({ path }) as RecordValue) ??
    delivery?.files ??
    overview.files;
  const selected = delivery
    ? files.find((file) => file.path === delivery.path)
    : (files.find(
        (file) =>
          `${source}:${identifier}:${changeFileKey(file)}` === selection,
      ) ?? files[0]);
  const error = !delivery && overview.error?.message;
  const refresh = delivery
    ? () => setDeliveryRefresh((value) => value + 1)
    : overview.refresh;
  const empty = (title: string, description?: string) => (
    <div className="changes-panel-empty">
      <div className="changes-panel-empty-icon" aria-hidden="true">
        <Glyph name="diff" size={26} />
      </div>
      <h3>{t(title)}</h3>
      {description && <p>{t(description)}</p>}
    </div>
  );

  return (
    <section className="changes-panel">
      <div
        className="change-source-tabs"
        role="tablist"
        aria-label={t("Change source")}
      >
        {(["git", "agent"] as const).map((value, index) => (
          <button
            key={value}
            type="button"
            role="tab"
            id={`${id}-${value}`}
            aria-controls={`${id}-panel`}
            aria-selected={source === value}
            tabIndex={source === value ? 0 : -1}
            onClick={() => {
              if (source !== value) selectSource(value);
            }}
            onKeyDown={(event) => {
              if (
                !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)
              )
                return;
              event.preventDefault();
              const next =
                event.key === "Home" ? 0 : event.key === "End" ? 1 : 1 - index;
              if (index !== next) selectSource(next === 0 ? "git" : "agent");
              const buttons =
                event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
                  "[role=tab]",
                );
              buttons?.[next]?.focus();
            }}
          >
            <Glyph name={value === "git" ? "branch" : "files"} size={15} />
            {t(
              value === "git"
                ? "Git workspace"
                : checkpoint
                  ? "Selected checkpoint"
                  : delivery
                    ? "Selected task"
                    : "Latest task",
            )}
          </button>
        ))}
      </div>
      <div
        className="change-source-panel"
        role="tabpanel"
        id={`${id}-panel`}
        aria-labelledby={`${id}-${source}`}
      >
        <header className="changes-panel-header">
          <div className="changes-panel-heading">
            <div className="changes-panel-title">
              <h3>
                {t(
                  source === "git"
                    ? "Uncommitted changes"
                    : checkpoint
                      ? "Checkpoint file changes"
                      : "Confirmed task changes",
                )}
              </h3>
              {(delivery || overview.loaded) && (
                <Badge>
                  {checkpoint?.pathCount ??
                    (delivery ? files.length : number(overview.row.total))}
                </Badge>
              )}
            </div>
            <p>
              {t(
                source === "git"
                  ? "Current workspace, including staged and untracked files."
                  : checkpoint
                    ? "Comparing the verification snapshots saved at this checkpoint."
                    : delivery
                      ? "Files recorded in this delivery."
                      : "The most recent task in this session that changed files.",
              )}
            </p>
            {source === "git" && overview.row.state === "ready" && (
              <p className="change-branch" data-no-i18n>
                <Glyph name="branch" size={13} />
                {text(overview.row.branch) || t("Detached HEAD")}
                {!overview.row.head && <span>{t("No commits yet")}</span>}
              </p>
            )}
            {latestTask && !!overview.row.status && (
              <Badge>{t(text(overview.row.status))}</Badge>
            )}
          </div>
          {delivery ? (
            <Button onClick={() => selectSource("agent")}>
              {t("Show latest task")}
            </Button>
          ) : (
            <IconButton
              icon="refresh"
              label={t("Refresh changes")}
              disabled={!context.connected || !identifier || overview.loading}
              className={overview.loading ? "change-refresh-loading" : ""}
              onClick={overview.refresh}
            />
          )}
        </header>
        {!delivery && observation.error && (
          <p className="change-state-notice" role="status">
            {t(
              "Live file updates are unavailable. You can still refresh manually.",
            )}
          </p>
        )}
        {latestTask && (
          <WorkingCopyNotice
            copyId={copyId}
            copy={copy.row}
            error={copy.error}
          />
        )}
        {latestTask && number(overview.row.unknown_operations) > 0 && (
          <p className="change-state-notice" role="status">
            {t(
              "Some operations have an unknown result. Only confirmed changes are listed.",
            )}
          </p>
        )}
        {latestTask && number(overview.row.active_operations) > 0 && (
          <p className="change-state-notice" role="status">
            {t(
              "File operations are still running. Refresh to see newly confirmed changes.",
            )}
          </p>
        )}
        {!context.connected ? (
          empty("Connect to CoreService to view changes.")
        ) : error ? (
          <div className="change-state-notice" role="alert">
            <p>{t(error)}</p>
            <Button onClick={overview.refresh}>{t("Refresh changes")}</Button>
          </div>
        ) : !identifier ? (
          empty(
            source === "git"
              ? "Select a workspace to view Git changes."
              : "No task in this session yet.",
          )
        ) : !delivery && !overview.loaded ? (
          empty("Loading changes…")
        ) : source === "git" && overview.row.state === "not_repository" ? (
          empty(
            "This workspace is not in a Git repository.",
            "Task changes remain available without Git.",
          )
        ) : files.length === 0 ? (
          empty(
            source === "git"
              ? "Your working tree is clean."
              : "No task in this session has changed files yet.",
          )
        ) : (
          <div className="change-review-layout">
            <aside
              className="change-tree-sidebar"
              aria-label={t("Changed files")}
            >
              {(source === "git" ? groups : [{ area: "", label: "Files" }]).map(
                (group) => {
                  const groupFiles = files.filter(
                    (file) => source === "agent" || file.area === group.area,
                  );
                  if (!groupFiles.length) return null;
                  return (
                    <ChangedFileTree
                      key={`${source}:${identifier}:${group.area}`}
                      files={groupFiles}
                      label={group.label}
                      area={group.area}
                      selected={selected}
                      reveal={delivery}
                      onSelect={(file) =>
                        delivery
                          ? onDeliveryChange?.({
                              ...delivery,
                              path: text(file.path),
                            })
                          : setSelection(
                              `${source}:${identifier}:${changeFileKey(file)}`,
                            )
                      }
                    />
                  );
                },
              )}
              {!delivery && overview.moreError && (
                <p className="change-state-notice" role="alert">
                  {t(overview.moreError)}
                </p>
              )}
              {checkpoint &&
                files.length < checkpoint.pathCount &&
                (inventory.error ? (
                  <div className="change-state-notice" role="alert">
                    <p>{t(inventory.error)}</p>
                    <Button onClick={inventory.retry}>{t("Retry")}</Button>
                  </div>
                ) : (
                  <p className="change-state-notice" role="status">
                    {t("Loading checkpoint details…")}
                  </p>
                ))}
              {!delivery && overview.next !== undefined && (
                <Button
                  disabled={overview.moreLoading || overview.loading}
                  onClick={() => void overview.loadMore()}
                >
                  {t(overview.moreLoading ? "Loading…" : "Load more changes")}
                </Button>
              )}
            </aside>
            {selected && (
              <FileChangeDetails
                key={`${source}:${identifier}:${checkpoint?.checkpointId ?? delivery?.messageId ?? ""}:${changeFileKey(selected)}`}
                source={source}
                identifier={
                  delivery?.runId ??
                  (source === "git" ? identifier : text(overview.row.run_id))
                }
                file={selected}
                revision={delivery ? undefined : text(overview.row.revision)}
                deliveryMessageId={delivery?.messageId}
                checkpointId={checkpoint?.checkpointId}
                observation={delivery ? deliveryRefresh : overview.data}
                refreshing={!delivery && overview.loading}
                onRefresh={refresh}
              />
            )}
          </div>
        )}
      </div>
    </section>
  );
}
