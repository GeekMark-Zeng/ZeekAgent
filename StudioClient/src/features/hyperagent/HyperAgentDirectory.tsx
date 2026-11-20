import { useEffect, useState, useSyncExternalStore } from "react";
import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../state/records";
import { serviceScope } from "../../state/service-scope";
import { Button, Glyph, IconButton, statusText } from "../../ui";
import { RunningSpinner } from "../conversation/RunningSpinner";
import "./directory.css";

function useDirectoryPage(
  operation: "listHyperWorkspaces" | "listHyperAgents",
  filters: Record<string, string>,
) {
  const [trail, setTrail] = useState<string[]>([]);
  const cursor = trail.at(-1);
  const { api } = useClient();
  const options = {
    query: { ...filters, limit: 50, ...(cursor && { cursor }) },
  };
  const key = api.key(operation, options);
  const page = useQuery(operation, options);
  useEffect(() => () => api.evict(operation, options), [api, key]);
  const next = text(page.row.next_cursor);
  return {
    ...page,
    number: trail.length + 1,
    previous: trail.length ? () => setTrail(trail.slice(0, -1)) : undefined,
    next:
      next && !trail.includes(next)
        ? () => setTrail([...trail, next])
        : undefined,
  };
}

function Pager({ page }: { page: ReturnType<typeof useDirectoryPage> }) {
  if (!page.previous && !page.next) return null;
  return (
    <div className="hyper-pager">
      <IconButton
        icon="back"
        label="Previous page"
        disabled={!page.previous}
        onClick={page.previous}
      />
      <span>{page.number}</span>
      <IconButton
        icon="right"
        label="Next page"
        disabled={!page.next}
        onClick={page.next}
      />
    </div>
  );
}

function PageMessage({
  page,
  empty,
}: {
  page: ReturnType<typeof useDirectoryPage>;
  empty: string;
}) {
  const t = useTranslation();
  if (page.error)
    return (
      <div className="hyper-empty" role="alert">
        <p>{page.error.message}</p>
        <Button
          icon="refresh"
          onClick={() => void page.reload().catch(() => {})}
        >
          Retry
        </Button>
      </div>
    );
  if (!page.loaded)
    return (
      <p className="hyper-empty" role="status">
        {t("Loading…")}
      </p>
    );
  return page.rows.length ? null : <p className="hyper-empty">{t(empty)}</p>;
}

function Workspaces({
  filter,
  selected,
  choose,
}: {
  filter: string;
  selected: string;
  choose: (id: string) => void;
}) {
  const page = useDirectoryPage(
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
          <Glyph name="tower" />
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
            </span>
          </button>
        ))}
        <Pager page={page} />
      </>
    </Localized>
  );
}

function Agents({ workspaceId }: { workspaceId: string }) {
  const client = useClient();
  const page = useDirectoryPage(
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
          return (
            <button
              className="hyper-directory-row hyper-agent-row"
              key={text(row.session_id)}
              onClick={() => {
                client.selectWorkspace(text(row.workspace_id));
                client.selectSession(text(row.session_id));
              }}
            >
              <Glyph name="chat" />
              <span className="hyper-row-copy" data-no-i18n>
                <strong>{text(row.session_title)}</strong>
                <small>{text(row.workspace_name)}</small>
              </span>
              <span className="hyper-agent-status">
                {status === "running" && (
                  <RunningSpinner
                    label={t("Running")}
                    className="hyper-running"
                    size={13}
                  />
                )}
                {t(status ? statusText(status) : "Idle")}
              </span>
              <Glyph name="chevron" />
            </button>
          );
        })}
        <Pager page={page} />
      </>
    </Localized>
  );
}

function Directory() {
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
          <div className="hyper-directory-list">
            <Agents key={selected} workspaceId={selected} />
          </div>
        </section>
      </div>
    </Localized>
  );
}

export function HyperAgentDirectory() {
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
  return <Directory key={JSON.stringify([serviceScope(client), generation])} />;
}
