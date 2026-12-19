import { useEffect, useId, useRef, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { nameOf, text } from "../../../../../packages/client-core/records";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { useModalFocus } from "../shared/use-modal-focus";
import { useConversationSearch } from "./use-conversation-search";
import { useSessionWorkspaces } from "./use-session-workspaces";
import { workspacePathHints } from "../../../../../packages/client-core/workspaces/workspace-path-hints";
import "./conversation-search.css";

export function ConversationSearchDialog() {
  const {
    connected,
    endpoint,
    closeDialog,
    selectSession,
    workspaceId,
    selectWorkspace,
  } = useClient();
  const originalEndpoint = useRef(endpoint);
  const panel = useRef<HTMLElement>(null);
  const listId = useId();
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(0);
  const search = useConversationSearch(query);
  const workspaces = useQuery("listWorkspaces");
  const projects = useSessionWorkspaces(search.results.map(({ session }) => session), workspaces.rows);
  const workspaceHints = workspacePathHints(projects.values());
  const t = useTranslation();
  useModalFocus(panel, closeDialog);
  useEffect(() => {
    if (endpoint !== originalEndpoint.current) closeDialog();
  }, [endpoint, closeDialog]);
  useEffect(() => setSelected(0), [query]);
  const active = Math.min(selected, Math.max(0, search.results.length - 1));
  useEffect(() => {
    document
      .getElementById(`${listId}-${active}`)
      ?.scrollIntoView?.({ block: "nearest" });
  }, [active, listId]);
  const open = (index: number) => {
    const row = search.results[index];
    if (!row) return;
    const targetWorkspace = text(row.session.workspace_id);
    if (workspaceId && workspaceId !== targetWorkspace)
      selectWorkspace(targetWorkspace);
    selectSession(text(row.session.id));
    closeDialog();
  };
  return (
    <Localized>
      <div
        className="conversation-search-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) closeDialog();
        }}
      >
        <section
          ref={panel}
          className="conversation-search"
          role="dialog"
          aria-modal="true"
          aria-label="Search sessions"
        >
          <header className="conversation-search-heading">
            <Glyph name="search" size={20} />
            <input
              data-autofocus
              role="combobox"
              aria-label="Search sessions"
              placeholder="Search titles and messages…"
              aria-autocomplete="list"
              aria-expanded="true"
              aria-controls={listId}
              aria-activedescendant={
                search.results.length ? `${listId}-${active}` : undefined
              }
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (["ArrowDown", "ArrowUp"].includes(event.key)) {
                  event.preventDefault();
                  setSelected(
                    (value) =>
                      (value +
                        (event.key === "ArrowDown" ? 1 : -1) +
                        search.results.length) %
                      Math.max(1, search.results.length),
                  );
                }
                if (event.key === "Enter") {
                  event.preventDefault();
                  open(active);
                }
              }}
            />
            <IconButton icon="close" label="Close" onClick={closeDialog} />
          </header>
          <div className="conversation-search-section">
            <span>{query.trim() ? "Search results" : "Recent sessions"}</span>
            {search.loading && (
              <span
                className="conversation-search-loading"
                aria-hidden="true"
              />
            )}
          </div>
          <div
            id={listId}
            className="conversation-search-results"
            role="listbox"
            aria-label="Sessions"
            aria-busy={search.loading}
          >
            {search.results.map(({ session, snippet }, index) => {
              const workspaceId = text(session.workspace_id);
              const workspace = projects.get(workspaceId);
              return (
                <button
                  key={text(session.id)}
                  id={`${listId}-${index}`}
                  type="button"
                  role="option"
                  tabIndex={-1}
                  aria-selected={active === index}
                  className={`conversation-search-result ${active === index ? "selected" : ""}`}
                  onMouseEnter={() => setSelected(index)}
                  onClick={() => open(index)}
                >
                  <Glyph name="chat" size={18} />
                  <span className="conversation-search-copy" data-no-i18n>
                    <strong>{nameOf(session)}</strong>
                    {snippet && <small>{snippet}</small>}
                  </span>
                  <span className="conversation-search-meta" data-no-i18n data-tooltip={text(workspace?.root_path)}>
                    {workspace
                      ? nameOf(workspace)
                      : t(workspaceId ? "Workspace" : "No workspace")}
                    {workspaceHints.has(workspaceId) && <small>{workspaceHints.get(workspaceId)}</small>}
                    {!!session.archived && <small>{t("Archived")}</small>}
                  </span>
                </button>
              );
            })}
            {!connected && (
              <p className="conversation-search-empty">
                Connect to CoreService to search sessions.
              </p>
            )}
            {connected && !search.results.length && (
              <p className="conversation-search-empty" role="status">
                {search.loading
                  ? "Searching sessions…"
                  : query.trim()
                    ? "No matching sessions."
                    : "No sessions yet."}
              </p>
            )}
          </div>
          {search.error && (
            <div className="conversation-search-error" role="alert">
              <span data-no-i18n>{t(search.error.message)}</span>
              <button type="button" onClick={search.retry}>
                Retry search
              </button>
            </div>
          )}
          <footer className="conversation-search-footer">
            <span>
              <kbd>↑</kbd>
              <kbd>↓</kbd> <span>Navigate</span> <kbd>Enter</kbd>{" "}
              <span>Open</span> <kbd>Esc</kbd> <span>Close</span>
            </span>
            {search.hasMore && (
              <button
                type="button"
                disabled={search.loading}
                onClick={() => void search.loadMore()}
              >
                Load more
              </button>
            )}
          </footer>
        </section>
      </div>
    </Localized>
  );
}
