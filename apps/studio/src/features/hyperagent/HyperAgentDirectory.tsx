import { useState, useSyncExternalStore } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useCoordinationPage, PageMessage, Pager } from "./CoordinationPage";
import { text } from "../../../../../packages/client-core/records";
import { serviceScope } from "../../../../../packages/client-core/service-scope";
import { Button, Glyph, IconButton, statusText } from "../../../../../packages/design-system/ui";
import { RunningSpinner } from "../conversation/RunningSpinner";
import "./directory.css";
import { WorkspaceRecentWork } from "./WorkspaceRecentWork";
import { WorkspacePurposeBasis } from "./WorkspacePurposeBasis";
import { confirmedAliases } from "./WorkspaceTargets";

function Workspaces({
  filter,
  selected,
  choose,
}: {
  filter: string;
  selected: string;
  choose: (id: string) => void;
}) {
  const page = useCoordinationPage(
    "listHyperWorkspaces",
    filter ? { query: filter } : {},
  );
  return (
    <Localized>
      <>
        <button
          className="hyper-directory-row hyper-all"
          aria-pressed={!selected}
          onClick={() => choose("")}
        >
          <Glyph name="hyperAgent" />
          <strong>All workspaces</strong>
        </button>
        <PageMessage page={page} empty="No matching workspaces." />
        {page.rows.map((row) => (
          <button
            className="hyper-directory-row"
            key={text(row.id)}
            aria-pressed={selected === row.id}
            onClick={() => choose(text(row.id))}
          >
            <Glyph name="folder" />
            <span className="hyper-row-copy" data-no-i18n>
              <strong>{text(row.name)}</strong>
              <small
                className="hyper-workspace-path"
                title={text(row.root_path)}
              >
                <bdi dir="ltr">{text(row.root_path)}</bdi>
              </small>
              {!!row.description && <small>{text(row.description)}</small>}
              {confirmedAliases(row).length > 0 && (
                <small>{confirmedAliases(row).join(" · ")}</small>
              )}
            </span>
          </button>
        ))}
        <Pager page={page} />
      </>
    </Localized>
  );
}

type NewSessionTask = { startTask?: (session: string) => void };

function Agents({ workspaceId, startTask }: { workspaceId: string } & NewSessionTask) {
  const client = useClient();
  const page = useCoordinationPage(
    "listHyperAgents",
    workspaceId ? { workspace_id: workspaceId } : {},
  );
  const t = useTranslation();
  return (
    <Localized>
      <>
        <PageMessage page={page} empty="No workspace sessions in this view." />
        {page.rows.map((row) => {
          const status = text(row.run_status);
          const session = text(row.session_id);
          return (
            <div
              className="hyper-directory-agent"
              role="group"
              aria-label={text(row.session_title)}
              key={session}
            >
              <button
                className="hyper-directory-row hyper-agent-row"
                onClick={() => {
                  client.selectWorkspace(text(row.workspace_id));
                  client.selectSession(session);
                }}
              >
                <Glyph name="chat" />
                <span className="hyper-row-copy" data-no-i18n>
                  <strong>{text(row.session_title)}</strong>
                  <small>{text(row.workspace_name)}</small>
                </span>
                <span className="hyper-agent-status">
                  {status === "running" && (
                    <RunningSpinner label={t("Running")} className="hyper-running" size={13} />
                  )}
                  {t(status ? statusText(status) : "Idle")}
                </span>
                <Glyph name="chevron" />
              </button>
              {startTask && (
                <IconButton
                  type="button"
                  icon="plus"
                  label="Start a new task in this session"
                  className="hyper-session-new"
                  onClick={() => startTask(session)}
                />
              )}
            </div>
          );
        })}
        <Pager page={page} />
      </>
    </Localized>
  );
}

function Directory({ startTask }: NewSessionTask) {
  const [draft, setDraft] = useState("");
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState("");
  const t = useTranslation();
  return (
    <Localized>
      <div className="hyper-directory">
        <section aria-label={t("Workspaces")}>
          <header className="hyper-section-heading">
            <Glyph name="folder" />
            <h2>Workspaces</h2>
          </header>
          <form
            className="hyper-search"
            onSubmit={(e) => {
              e.preventDefault();
              setFilter(draft.trim());
            }}
          >
            <input
              type="search"
              aria-label={t("Search workspaces")}
              placeholder={t("Search workspaces")}
              value={draft}
              maxLength={512}
              onChange={(e) => {
                setDraft(e.target.value);
                if (!e.target.value) setFilter("");
              }}
            />
            <IconButton type="submit" icon="search" label="Search workspaces" />
          </form>
          <div className="hyper-directory-list">
            <Workspaces
              key={filter}
              filter={filter}
              selected={selected}
              choose={setSelected}
            />
          </div>
        </section>
        <section aria-label={t("Workspace agents")}>
          <header className="hyper-section-heading">
            <Glyph name="users" />
            <h2>Workspace agents</h2>
          </header>
          <div className="hyper-directory-list" key={selected}>
            {selected && (
              <div className="hyper-workspace-facts">
                <WorkspacePurposeBasis workspaceId={selected} />
                <WorkspaceRecentWork workspaceId={selected} />
              </div>
            )}
            <Agents workspaceId={selected} startTask={startTask} />
          </div>
        </section>
      </div>
    </Localized>
  );
}

export function HyperAgentDirectory({ startTask }: NewSessionTask) {
  const client = useClient();
  const generation = useSyncExternalStore(
    client.api.subscribe,
    () => client.api.connectionGeneration,
  );
  if (!client.connected)
    return (
      <Localized>
        <p className="hyper-empty">Connect to view workspace agents.</p>
      </Localized>
    );
  return <Directory key={JSON.stringify([serviceScope(client), generation])} startTask={startTask} />;
}
