import { useId, useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text, type RecordValue } from "../../state/records";
import { Badge, Button, Glyph, IconButton } from "../../ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { FileChangeDetails } from "./FileChangeDetails";
import { WorkingCopyNotice } from "./WorkingCopyNotice";
import {
  changeFileKey,
  useChangeOverview,
  type ChangeSource,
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
  run = {},
  runId = "",
  resolvingRun = false,
  runError = "",
}: {
  session: RecordValue;
  run?: RecordValue;
  runId?: string;
  resolvingRun?: boolean;
  runError?: string;
}) {
  const t = useTranslation();
  const context = useClient();
  const visible = usePanelVisible();
  const id = useId();
  const [source, setSource] = useState<ChangeSource>("git");
  const [selection, setSelection] = useState("");
  const workspace =
    text(session.workspace_id) || (!session.id ? context.workspaceId : "");
  const latestRun = runId || text(run.id) || text(session.active_run_id);
  const identifier = source === "git" ? workspace : latestRun;
  const overview = useChangeOverview(source, identifier, text(run.status));
  const copyId = text(session.working_copy_id);
  const copy = useQuery(
    "getWorkingCopy",
    { path: { copy_id: copyId } },
    source === "agent" && !!copyId && visible,
  );
  const selected =
    overview.files.find(
      (file) => `${source}:${identifier}:${changeFileKey(file)}` === selection,
    ) ?? overview.files[0];
  const waiting = source === "agent" && resolvingRun;
  const error = overview.error?.message || (source === "agent" ? runError : "");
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
            onClick={() => setSource(value)}
            onKeyDown={(event) => {
              if (
                !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)
              )
                return;
              event.preventDefault();
              const next =
                event.key === "Home" ? 0 : event.key === "End" ? 1 : 1 - index;
              setSource(next === 0 ? "git" : "agent");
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
        <header className="changes-panel-header">
          <div className="changes-panel-heading">
            <div className="changes-panel-title">
              <h3>
                {t(
                  source === "git"
                    ? "Uncommitted changes"
                    : "Confirmed task changes",
                )}
              </h3>
              {overview.loaded && <Badge>{number(overview.row.total)}</Badge>}
            </div>
            <p>
              {t(
                source === "git"
                  ? "Current workspace, including staged and untracked files."
                  : "Recorded changes from this conversation's latest run.",
              )}
            </p>
            {source === "git" && overview.row.state === "ready" && (
              <p className="change-branch" data-no-i18n>
                <Glyph name="branch" size={13} />
                {text(overview.row.branch) || t("Detached HEAD")}
                {!overview.row.head && <span>{t("No commits yet")}</span>}
              </p>
            )}
            {source === "agent" && !!overview.row.status && (
              <Badge>{t(text(overview.row.status))}</Badge>
            )}
          </div>
          <IconButton
            icon="refresh"
            label={t("Refresh changes")}
            disabled={!context.connected || !identifier || overview.loading}
            className={overview.loading ? "change-refresh-loading" : ""}
            onClick={overview.refresh}
          />
        </header>
        {source === "agent" && (
          <WorkingCopyNotice
            copyId={copyId}
            copy={copy.row}
            error={copy.error}
          />
        )}
        {source === "agent" && number(overview.row.unknown_operations) > 0 && (
          <p className="change-state-notice" role="status">
            {t(
              "Some operations have an unknown result. Only confirmed changes are listed.",
            )}
          </p>
        )}
        {source === "agent" && number(overview.row.active_operations) > 0 && (
          <p className="change-state-notice" role="status">
            {t(
              "File operations are still running. Refresh to see newly confirmed changes.",
            )}
          </p>
        )}
        {!context.connected ? (
          empty("Connect to CoreService to view changes.")
        ) : waiting ? (
          empty("Finding the latest task…")
        ) : error ? (
          <div className="change-state-notice" role="alert">
            <p>{t(error)}</p>
            <Button onClick={overview.refresh}>{t("Refresh changes")}</Button>
          </div>
        ) : !identifier ? (
          empty(
            source === "git"
              ? "Select a workspace to view Git changes."
              : "No task in this conversation yet.",
          )
        ) : !overview.loaded ? (
          empty("Loading changes…")
        ) : source === "git" && overview.row.state === "not_repository" ? (
          empty(
            "This workspace is not in a Git repository.",
            "Task changes remain available without Git.",
          )
        ) : overview.files.length === 0 ? (
          empty(
            source === "git"
              ? "Your working tree is clean."
              : "No confirmed file changes in this task.",
          )
        ) : (
          <>
            <div className="change-file-list">
              {(source === "git" ? groups : [{ area: "", label: "Files" }]).map(
                (group) => {
                  const files = overview.files.filter(
                    (file) => source === "agent" || file.area === group.area,
                  );
                  if (!files.length) return null;
                  return (
                    <section
                      className="change-file-group"
                      key={group.area}
                      aria-label={t(group.label)}
                    >
                      <h4>
                        {t(group.label)}
                        <span>{files.length}</span>
                      </h4>
                      {files.map((file) => (
                        <button
                          key={changeFileKey(file)}
                          type="button"
                          aria-label={
                            source === "git"
                              ? `${t(group.label)}: ${text(file.path)}`
                              : text(file.path)
                          }
                          aria-pressed={
                            selected &&
                            changeFileKey(selected) === changeFileKey(file)
                          }
                          onClick={() =>
                            setSelection(
                              `${source}:${identifier}:${changeFileKey(file)}`,
                            )
                          }
                        >
                          <Glyph name="file" size={15} />
                          <span className="change-file-path" data-no-i18n>
                            {text(file.path)}
                          </span>
                          <span className="change-line-stats" data-no-i18n>
                            {typeof file.added_lines === "number" &&
                            typeof file.deleted_lines === "number" ? (
                              <>
                                <em>+{file.added_lines}</em>
                                <b>-{file.deleted_lines}</b>
                              </>
                            ) : (
                              <span>—</span>
                            )}
                          </span>
                        </button>
                      ))}
                    </section>
                  );
                },
              )}
              {overview.moreError && (
                <p className="change-state-notice" role="alert">
                  {t(overview.moreError)}
                </p>
              )}
              {overview.next !== undefined && (
                <Button
                  disabled={overview.moreLoading || overview.loading}
                  onClick={() => void overview.loadMore()}
                >
                  {t(overview.moreLoading ? "Loading…" : "Load more changes")}
                </Button>
              )}
            </div>
            {selected && (
              <FileChangeDetails
                key={`${source}:${identifier}:${changeFileKey(selected)}`}
                source={source}
                identifier={identifier}
                file={selected}
                revision={text(overview.row.revision)}
                observation={overview.data}
                refreshing={overview.loading}
                onRefresh={overview.refresh}
              />
            )}
          </>
        )}
      </div>
    </section>
  );
}
