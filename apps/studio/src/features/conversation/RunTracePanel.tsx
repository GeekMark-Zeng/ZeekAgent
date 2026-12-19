import {
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { text } from "../../../../../packages/client-core/records";
import { Button, Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { mainContextInvocation } from "../../../../../packages/client-core/conversation/context-owners";
import { ContextOwnerLabel } from "./ContextOwner";
import { TraceDetailRow } from "./trace-detail";
import { usePanelVisible } from "../docking/panel-visibility";
import {
  buildTrace,
  filterTrace,
  traceCategories,
  traceStatus,
  type TraceCategory,
  type TraceFilter,
  type TraceInput,
  type TraceRow,
} from "./trace-model";
import "./trace-panel.css";

const pageSize = 100;
const overviewSize = 72;
const categoryIcons: Record<TraceFilter, IconName> = {
  retry: "refresh",
  all: "menu",
  input: "send",
  context: "files",
  reasoning: "sparkle",
  tool: "terminal",
  response: "chat",
};

function scrollToTraceBottom(element: HTMLElement | null) {
  if (element)
    element.scrollTop = Math.max(
      0,
      element.scrollHeight - element.clientHeight,
    );
}

function TraceOverview({
  rows,
  onSelect,
}: {
  rows: TraceRow[];
  onSelect: (index: number) => void;
}) {
  const t = useTranslation();
  const stride = Math.max(1, Math.ceil(rows.length / overviewSize));
  const samples = Array.from(
    { length: Math.ceil(rows.length / stride) },
    (_, index) => {
      const start = index * stride;
      const end = Math.min(rows.length, start + stride);
      let representative = start;
      for (let cursor = start; cursor < end; cursor += 1) {
        if (
          rows[cursor].status === "Failed" ||
          rows[cursor].status === "Unknown effect"
        ) {
          representative = cursor;
          break;
        }
      }
      return { start, end, representative, row: rows[representative] };
    },
  );
  return (
    <div
      className="trace-overview"
      role="group"
      aria-label={t("Trace overview")}
    >
      <div className="trace-overview-caption">
        <span>{t("Recorded steps")}</span>
        <span>{t("Select a segment to navigate")}</span>
      </div>
      <div className="trace-overview-bars">
        {samples.map(({ start, end, representative, row }) => (
          <button
            type="button"
            key={start}
            className={`trace-overview-segment trace-${row.category}${["Failed", "Unknown effect"].includes(row.status) ? " trace-failed" : ""}`}
            aria-label={`${t("Trace step")} ${start + 1}${end > start + 1 ? `–${end}` : ""} · ${t(traceCategories[row.category])}`}
            onClick={() => onSelect(representative)}
          />
        ))}
      </div>
    </div>
  );
}

export function RunTracePanel({
  messages,
  invocations,
  run,
  events,
  selectedInvocationId = "",
  loading = false,
  streamState = "",
  contexts,
  contextError,
  retryContexts,
}: TraceInput & {
  loading?: boolean;
  streamState?: string;
  contextError?: Error;
  retryContexts?: () => unknown;
}) {
  const panelVisible = usePanelVisible();
  const t = useTranslation();
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<TraceFilter>("all");
  const [page, setPage] = useState<number | null>(null);
  const [highlighted, setHighlighted] = useState("");
  const [scrollRevision, setScrollRevision] = useState(0);
  const requestedScroll = useRef<"top" | "bottom" | null>(null);
  const following = useRef(true);
  const deferredQuery = useDeferredValue(query);
  const listRef = useRef<HTMLOListElement>(null);
  const rows = useMemo(
    () =>
      panelVisible
        ? buildTrace(
            {
              messages,
              invocations,
              run,
              events,
              selectedInvocationId,
              contexts,
              streamState,
            },
            t,
          )
        : [],
    [
      panelVisible,
      messages,
      invocations,
      run,
      events,
      selectedInvocationId,
      contexts,
      streamState,
      t,
    ],
  );
  const filtered = useMemo(
    () => filterTrace(rows, category, deferredQuery, t),
    [rows, category, deferredQuery, t],
  );
  const lastPage = Math.max(0, Math.ceil(filtered.length / pageSize) - 1);
  const currentPage = Math.min(page ?? lastPage, lastPage);
  const start = currentPage * pageSize;
  const visible = filtered.slice(start, start + pageSize);
  const selected = invocations.find((item) => item.id === selectedInvocationId);
  const status = selectedInvocationId
    ? text(selected?.status)
    : text(run.status);
  useEffect(() => {
    following.current = true;
    setQuery("");
    setCategory("all");
    setPage(null);
    setHighlighted("");
  }, [selectedInvocationId]);
  useLayoutEffect(() => {
    const requested = requestedScroll.current;
    requestedScroll.current = null;
    if (requested === "top" && listRef.current) listRef.current.scrollTop = 0;
    else if ((page === null && following.current) || requested === "bottom")
      scrollToTraceBottom(listRef.current);
  }, [page, currentPage, rows, scrollRevision]);
  useEffect(() => {
    const element = listRef.current;
    if (page !== null || !element || typeof ResizeObserver === "undefined")
      return;
    const observer = new ResizeObserver(() => {
      if (following.current) scrollToTraceBottom(element);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [page]);
  useEffect(() => {
    const element = Array.from(listRef.current?.children || []).find(
      (child) => (child as HTMLElement).dataset.traceRowId === highlighted,
    );
    element?.scrollIntoView?.({ block: "nearest" });
  }, [highlighted, currentPage]);
  const choosePage = (next: number | null) => {
    following.current = next === null;
    setPage(next);
    setHighlighted("");
    requestedScroll.current = next === null ? "bottom" : "top";
    setScrollRevision((previous) => previous + 1);
  };
  const pauseFollowing = () => {
    following.current = false;
    if (page === null) setPage(currentPage);
  };
  return (
    <Localized>
      <section
        className="run-trace-panel"
        aria-label="Execution trace"
        aria-busy={loading}
      >
        <header className="trace-heading">
          <ContextOwnerLabel
            invocations={invocations}
            selected={selectedInvocationId}
            mainId={mainContextInvocation(invocations)}
            label="Trace owner"
          />
          <span
            className={`trace-heading-status${status === "running" ? " activity-loading" : ""}`}
          >
            {t(traceStatus(status) || streamState)}
          </span>
        </header>
        {contextError && (
          <div className="context-owner-list-error">
            <span>Unable to load context history.</span>
            <Button onClick={() => retryContexts?.()}>Retry</Button>
          </div>
        )}
        <div className="trace-toolbar">
          <label className="trace-search">
            <Glyph name="search" size={14} />
            <input
              type="search"
              aria-label="Search trace"
              placeholder="Search trace..."
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                choosePage(0);
              }}
            />
          </label>
          <MenuSelect
            label="Trace category"
            icon={categoryIcons.all}
            className="trace-category-picker"
            panelWidth={200}
            value={category}
            options={[
              { value: "all", label: t("All steps"), icon: categoryIcons.all },
              ...(Object.keys(traceCategories) as TraceCategory[]).map(
                (key) => ({
                  value: key,
                  label: t(traceCategories[key]),
                  icon: categoryIcons[key],
                }),
              ),
            ]}
            onChange={(value) => {
              setCategory(value as TraceFilter);
              choosePage(0);
            }}
          />
        </div>
        {filtered.length > 0 && (
          <TraceOverview
            rows={filtered}
            onSelect={(index) => {
              following.current = false;
              setPage(Math.floor(index / pageSize));
              setHighlighted(filtered[index].id);
            }}
          />
        )}
        <ol
          className="trace-list"
          aria-label="Recorded trace"
          ref={listRef}
          onScroll={(event) => {
            const element = event.currentTarget;
            if (
              event.target === element &&
              element.scrollHeight - element.clientHeight - element.scrollTop >
                24
            )
              pauseFollowing();
          }}
          onWheel={(event) => {
            if (!event.ctrlKey && event.deltaY < 0) pauseFollowing();
          }}
          onKeyDown={(event) => {
            if (["ArrowUp", "PageUp", "Home"].includes(event.key))
              pauseFollowing();
          }}
          onClickCapture={pauseFollowing}
        >
          {visible.map((row, index) => (
            <TraceDetailRow
              key={row.id}
              row={row}
              ordinal={start + index + 1}
              highlighted={row.id === highlighted}
            />
          ))}
        </ol>
        {!filtered.length && (
          <div className="trace-empty" role="status">
            <Glyph name={loading ? "clock" : "activity"} size={24} />
            <p>
              {loading
                ? "Loading trace..."
                : rows.length
                  ? "No matching trace entries."
                  : "No recorded trace for this Agent yet."}
            </p>
          </div>
        )}
        <footer className="trace-footer">
          <span className="trace-range" aria-live="polite">
            {filtered.length
              ? `${start + 1}–${Math.min(start + pageSize, filtered.length)} / ${filtered.length}`
              : "0"}
          </span>
          <div className="trace-pagination">
            <button
              type="button"
              aria-label="Previous trace page"
              disabled={currentPage === 0}
              onClick={() => choosePage(currentPage - 1)}
            >
              <Glyph name="chevron" className="trace-previous" size={15} />
            </button>
            <button
              type="button"
              aria-label="Next trace page"
              disabled={currentPage === lastPage}
              onClick={() => choosePage(currentPage + 1)}
            >
              <Glyph name="chevron" size={15} />
            </button>
            <button
              type="button"
              className="trace-follow"
              aria-pressed={page === null}
              onClick={() => choosePage(null)}
            >
              <Glyph name="down" size={13} />
              Follow latest
            </button>
          </div>
        </footer>
      </section>
    </Localized>
  );
}
