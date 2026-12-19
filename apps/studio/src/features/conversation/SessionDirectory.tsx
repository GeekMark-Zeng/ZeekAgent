import { Component, createRef, useEffect, useRef, useState, type ReactNode } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import type { QueryState } from "../../../../../packages/client-core/api";
import type { DirectoryOperation } from "../../../../../packages/client-core/workspaces/directory-page";
import { useQuerySnapshot } from "../../state/queries";
import { record } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";

type ListProps = { children: ReactNode; count: number };
type Anchor = { row: Element; top: number };

// A page may add sessions inside an earlier group. Measure at commit time so a
// scroll made while the request was pending is never undone.
export class SessionList extends Component<ListProps> {
  private list = createRef<HTMLDivElement>();

  getSnapshotBeforeUpdate(previous: ListProps): Anchor | null {
    const list = this.list.current;
    if (!list || previous.count >= this.props.count || list.scrollTop <= 0) return null;
    const bounds = list.getBoundingClientRect();
    // The first point can fall in the gap between workspace groups.
    for (const offset of [1, 15]) {
      const hit = document.elementFromPoint(bounds.left + bounds.width / 2, bounds.top + offset);
      const row = hit?.closest(".session-item, .session-workspace-heading");
      if (row && list.contains(row)) return { row, top: row.getBoundingClientRect().top };
    }
    return null;
  }

  componentDidUpdate(_previous: ListProps, _state: unknown, anchor?: Anchor | null) {
    const list = this.list.current;
    if (anchor && list?.contains(anchor.row))
      list.scrollTop += anchor.row.getBoundingClientRect().top - anchor.top;
  }

  render() {
    return (
      <Localized>
        <div ref={this.list} className="session-list" aria-label="Sessions">
          {this.props.children}
        </div>
      </Localized>
    );
  }
}

const directories = ["listWorkspaces", "listSessions"] as const;
type Page = { operation: DirectoryOperation; cursor: unknown };

function cursorOf(page: QueryState) {
  return record(page.data).next_cursor;
}

export function DirectoryEnd() {
  const { api, connected, notice } = useClient();
  const folders = useQuerySnapshot(api, api.key("listWorkspaces"));
  const chats = useQuerySnapshot(api, api.key("listSessions"));
  const marker = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState<Page[]>([]);
  const ready = connected && !folders.loading && !chats.loading && !!(cursorOf(folders) || cursorOf(chats));
  const retry = useRef<(operations: DirectoryOperation[]) => void>(undefined);
  const retryable = failed.filter(
    (page) => page.cursor === cursorOf(page.operation === "listWorkspaces" ? folders : chats),
  );

  useEffect(() => {
    const end = marker.current;
    const root = end?.parentElement;
    if (!ready || !end || !root || typeof IntersectionObserver === "undefined") return;
    let pending = false;
    let disposed = false;
    let failures: Page[] = [];
    const more = async (operations: readonly DirectoryOperation[]) => {
      if (pending || disposed) return;
      pending = true;
      const filling = root.clientHeight > 0 && root.scrollHeight <= root.clientHeight;
      const pages = operations.map((operation) => ({
        operation,
        cursor: cursorOf(api.snapshot(api.key(operation))),
      }));
      const results = await Promise.allSettled(operations.map((op) => api.appendDirectoryPage(op)));
      if (disposed) return;
      failures = pages.filter((_, i) => results[i].status === "rejected");
      const error = results.find((result) => result.status === "rejected");
      if (error) notice(error.reason.message);
      if (error || operations !== directories) setFailed(failures);
      pending = false;
      // After a short page the marker may remain visible for the entire frame,
      // including a quick scroll to the new end. Request a fresh observation.
      if (filling && !error && results.some((result) => result.status === "fulfilled" && result.value)) {
        observer.disconnect();
        observer.observe(end);
      }
    };
    retry.current = more;
    const observer = new IntersectionObserver(
      (entries) => {
        if (
          entries.at(-1)?.isIntersecting &&
          !failures.some((page) => cursorOf(api.snapshot(api.key(page.operation))) === page.cursor)
        )
          void more(directories);
      },
      { root },
    );
    observer.observe(end);
    return () => {
      disposed = true;
      observer.disconnect();
      retry.current = undefined;
    };
  }, [api, ready, notice]);

  return (
    <>
      <div className="session-directory-end" aria-hidden="true" ref={marker} />
      {ready && !!retryable.length && (
        <Button
          icon="refresh"
          iconOnly={false}
          onClick={() => retry.current?.(retryable.map((page) => page.operation))}
        >
          Retry
        </Button>
      )}
    </>
  );
}
