import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { useId, useMemo, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Badge, Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { usePanelVisible } from "../docking/panel-visibility";
import {
  useCheckpointDetails,
  type CheckpointTarget,
} from "../shared/use-checkpoint-details";
import {
  checkpointPathCount,
  checkpointPaths,
  savedId,
  useCheckpointCatalog,
} from "../shared/checkpoint-catalog";
import { CheckpointChangePicker, TaskChangeScope } from "./TaskChangeScope";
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

function checkpointSelection(
  sessionId: string,
  row: RecordValue,
  desiredPath = "",
) {
  const paths = checkpointPaths(row);
  const pathCount = checkpointPathCount(row);
  return {
    sessionId,
    runId: text(row.source_run_id),
    checkpointId: savedId(row),
    pathCount,
    // A preview can omit the requested path. Only fetch a diff once its presence is confirmed.
    path:
      desiredPath && (paths.includes(desiredPath) || pathCount > paths.length)
        ? desiredPath
        : (paths[0] ?? ""),
    files: paths.map((path) => ({ path })),
  };
}

export function ChangesPanel({
  session,
  delivery: incoming,
  onDeliveryChange,
  onOpenCheckpoint,
}: {
  session: RecordValue;
  delivery?: DeliveryChange;
  onOpenCheckpoint?: (target: CheckpointTarget) => void;
  onDeliveryChange?: (change: DeliveryChange | undefined) => void;
}) {
  const t = useTranslation();
  const context = useClient();
  const visible = usePanelVisible();
  const id = useId();
  const [browsingSource, setBrowsingSource] = useState<ChangeSource>("git");
  const sessionId = text(session.id);
  const [localChange, setLocalChange] = useState<DeliveryChange>();
  const link = incoming ?? localChange;
  const delivery =
    link?.checkpointId && link.sessionId !== sessionId ? undefined : link;
  const setChange = onDeliveryChange ?? setLocalChange;
  const [anchor, setAnchor] = useState<{
    sessionId: string;
    runId: string;
    byCheckpoint: boolean;
    lastPoint?: string;
    preferredPath?: string;
  }>();
  const currentAnchor = anchor?.sessionId === sessionId ? anchor : undefined;
  const source = delivery ? "agent" : browsingSource;
  const externalPoint =
    delivery?.checkpointId && delivery.pathCount > 0 ? delivery : undefined;
  const byCheckpoint =
    source === "agent" &&
    (delivery ? !!delivery.checkpointId : !!currentAnchor?.byCheckpoint);
  const latestTask = source === "agent" && !byCheckpoint && !delivery;
  const selectSource = (value: ChangeSource) => {
    setBrowsingSource(value);
    setAnchor(undefined);
    if (delivery) setChange(undefined);
  };
  const [selection, setSelection] = useState("");
  const [deliveryRefresh, setDeliveryRefresh] = useState(0);
  const workspace =
    text(session.workspace_id) || (!session.id ? context.workspaceId : "");
  const observation = useWorkspaceFileEvents(workspace);
  const anchoredRun = currentAnchor?.runId;
  const identifier =
    delivery?.runId ??
    (source === "git" ? workspace : anchoredRun || sessionId);
  const overview = useChangeOverview(
    source,
    delivery || (byCheckpoint && anchoredRun) ? "" : identifier,
    source !== "git" || observation.ready,
    source === "agent" && !!anchoredRun,
  );
  const knownRun =
    delivery?.runId ||
    anchoredRun ||
    text(overview.row.run_id) ||
    text(session.active_run_id);
  const [openedPickerRun, setOpenedPickerRun] = useState<string>();
  const seek =
    openedPickerRun && (!knownRun || openedPickerRun === knownRun)
      ? "all"
      : knownRun || overview.loaded
        ? {
            runId: knownRun,
            checkpointId:
              externalPoint?.checkpointId ?? currentAnchor?.lastPoint,
            withFiles: true,
          }
        : undefined;
  const catalog = useCheckpointCatalog(
    sessionId,
    visible && byCheckpoint,
    seek,
  );
  const taskId =
    knownRun || (overview.loaded ? text(catalog.rows[0]?.source_run_id) : "");
  const points = catalog.rows.filter(
    (row) => row.source_run_id === taskId && checkpointPathCount(row) > 0,
  );
  const defaultPoint =
    points.find((row) => savedId(row) === currentAnchor?.lastPoint) ??
    points[0];
  const preferredPath =
    currentAnchor?.runId === taskId ? currentAnchor.preferredPath : undefined;
  const point = useMemo(
    () =>
      externalPoint ??
      (byCheckpoint && defaultPoint
        ? checkpointSelection(sessionId, defaultPoint, preferredPath)
        : undefined),
    [externalPoint, byCheckpoint, defaultPoint, sessionId, preferredPath],
  );
  const copyId = text(session.working_copy_id);
  const copy = useQuery(
    "getWorkingCopy",
    { path: { copy_id: copyId } },
    latestTask && !!copyId && visible,
  );
  const inventory = useCheckpointDetails(
    point,
    point && point.files.length < point.pathCount ? "paths" : undefined,
  );
  const checkpoint = useMemo(() => {
    if (!point || !inventory.data) return point;
    const { paths } = inventory.data;
    return {
      ...point,
      files: paths.map((path): RecordValue => ({ path })),
      path: paths.includes(point.path) ? point.path : (paths[0] ?? ""),
    };
  }, [point, inventory.data]);
  const target = byCheckpoint ? checkpoint : delivery;
  const files = target?.files ?? (byCheckpoint ? [] : overview.files);
  const selected = target
    ? target.path
      ? files.find((file) => file.path === target.path)
      : files[0]
    : (files.find(
        (file) =>
          `${source}:${identifier}:${changeFileKey(file)}` === selection,
      ) ?? files[0]);
  const catalogError = catalog.pageError || catalog.error?.message;
  const error =
    (!target && overview.error?.message) ||
    (byCheckpoint && !checkpoint && catalogError) ||
    (!files.length && inventory.error);
  const refresh = target
    ? () => setDeliveryRefresh((v) => v + 1)
    : overview.refresh;
  const selectRange = (next: boolean) => {
    setBrowsingSource("agent");
    setAnchor({
      sessionId,
      runId: taskId,
      byCheckpoint: next,
      lastPoint: checkpoint?.checkpointId ?? currentAnchor?.lastPoint,
      preferredPath: text(selected?.path),
    });
    if (selected) setSelection(`agent:${taskId}:${changeFileKey(selected)}`);
    if (delivery) setChange(undefined);
  };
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
        ref={bindTabIndicator}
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
            onClick={() => selectSource(value)}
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
            {t(value === "git" ? "Git workspace" : "Latest task")}
          </button>
        ))}
      </div>
      <div
        className="change-source-panel"
        role="tabpanel"
        id={`${id}-panel`}
        aria-labelledby={`${id}-${source}`}
      >
        <header
          className={
            source === "git"
              ? "changes-panel-header"
              : "changes-panel-header task-change-header"
          }
        >
          {source === "git" ? (
            <div className="changes-panel-heading">
              <div className="changes-panel-title">
                <h3>{t("Uncommitted changes")}</h3>
                {overview.loaded && <Badge>{number(overview.row.total)}</Badge>}
              </div>
              <p>
                {t("Current workspace, including staged and untracked files.")}
              </p>
              {overview.row.state === "ready" && (
                <p className="change-branch" data-no-i18n>
                  <Glyph name="branch" size={13} />
                  {text(overview.row.branch) || t("Detached HEAD")}
                  {!overview.row.head && <span>{t("No commits yet")}</span>}
                </p>
              )}
            </div>
          ) : (
            <TaskChangeScope
              selected={
                byCheckpoint
                  ? "checkpoint"
                  : delivery?.messageId
                    ? undefined
                    : "all"
              }
              canChoose={!!sessionId}
              changeRange={selectRange}
            />
          )}
          <div className="change-header-actions">
            {latestTask && !!overview.row.status && (
              <Badge>{t(text(overview.row.status))}</Badge>
            )}
            {!delivery && !byCheckpoint && (
              <IconButton
                icon="refresh"
                label={t("Refresh changes")}
                disabled={!context.connected || !identifier || overview.loading}
                className={overview.loading ? "change-refresh-loading" : ""}
                onClick={overview.refresh}
              />
            )}
          </div>
          {byCheckpoint && checkpoint && (
            <CheckpointChangePicker
              rows={points}
              selectedId={checkpoint.checkpointId}
              loading={!catalog.loaded || catalog.loadingMore}
              onOpenPicker={() => setOpenedPickerRun(taskId)}
              selectCheckpoint={(row) =>
                setChange(
                  checkpointSelection(sessionId, row, text(selected?.path)),
                )
              }
              openCheckpoint={
                onOpenCheckpoint
                  ? () =>
                      onOpenCheckpoint({
                        sessionId,
                        runId: checkpoint.runId,
                        checkpointId: checkpoint.checkpointId,
                      })
                  : undefined
              }
            />
          )}
        </header>
        {byCheckpoint && checkpoint && catalogError && (
          <div className="change-state-notice" role="alert">
            <span>{catalogError}</span>
            <Button onClick={() => void catalog.retry().catch(() => {})}>
              {t("Retry")}
            </Button>
          </div>
        )}
        {source === "git" && observation.error && (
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
            <Button
              onClick={
                inventory.error && !files.length
                  ? inventory.retry
                  : byCheckpoint
                    ? () => void catalog.retry().catch(() => {})
                    : overview.refresh
              }
            >
              {t("Retry")}
            </Button>
          </div>
        ) : !identifier ? (
          empty(
            source === "git"
              ? "Select a workspace to view Git changes."
              : "No task in this session yet.",
          )
        ) : byCheckpoint && !checkpoint ? (
          empty(
            catalog.loading || !catalog.loaded || catalog.more
              ? "Loading checkpoints…"
              : "This task has no checkpoints with file changes.",
          )
        ) : !target && !overview.loaded ? (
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
              : byCheckpoint
                ? inventory.data
                  ? "No file changes were recorded at this checkpoint."
                  : "Loading checkpoint details…"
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
                      reveal={target}
                      onSelect={(file) =>
                        target
                          ? setChange({
                              ...target,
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
              {!target && overview.moreError && (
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
              {!target && overview.next !== undefined && (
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
                  target?.runId ??
                  (source === "git" ? identifier : text(overview.row.run_id))
                }
                file={selected}
                revision={target ? undefined : text(overview.row.revision)}
                deliveryMessageId={delivery?.messageId}
                checkpointId={checkpoint?.checkpointId}
                observation={target ? deliveryRefresh : overview.data}
                refreshing={!target && overview.loading}
                onRefresh={refresh}
              />
            )}
          </div>
        )}
      </div>
    </section>
  );
}
