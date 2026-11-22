import {
  memo,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { request, type RequestOptions } from "../../bridge/channel-client";
import type { Schemas } from "../../contracts/models";
import {
  highlightCode,
  highlightFileLines,
  languageForPath,
} from "../../code-format";
import { useTranslation } from "../../i18n";
import { Button } from "../../ui";
import "./changes-panel.css";

type Page = Schemas["ChangeTextPage"];
type View = Page["view"];
type Row = Schemas["ChangeTextRow"];
type Operation =
  "getWorkspaceGitDiff" | "getRunChangeDiff" | "getWorkspacePreview";
const views: Record<View, string> = {
  diff: "Differences",
  full: "All lines",
  before: "Before change",
  after: "After change",
};

export function ChangeTextViewer({
  first,
  operation,
  options,
  onRefresh,
  contentOnly = false,
}: {
  first: Page;
  operation: Operation;
  options: RequestOptions;
  onRefresh: () => void;
  contentOnly?: boolean;
}) {
  const t = useTranslation();
  const [view, setView] = useState<View>(first.view);
  return (
    <>
      {!contentOnly && <div
        className="change-view-options"
        role="group"
        aria-label={t("File view")}
      >
        {(Object.keys(views) as View[]).map((key) => (
          <button
            type="button"
            key={key}
            aria-pressed={view === key}
            onClick={() => setView(key)}
          >
            {t(views[key])}
          </button>
        ))}
      </div>}
      <TextWindow
        key={view}
        source={contentOnly}
        {...{ first, view, operation, options, onRefresh }}
      />
    </>
  );
}

const TextRow = memo(function TextRow({
  row,
  path,
  height,
  source = false,
  html,
}: {
  row?: Row;
  path: string;
  height: number;
  source?: boolean;
  html?: string;
}) {
  const marker = row?.continuation
    ? ""
    : row?.kind === "added"
      ? "+"
      : row?.kind === "removed"
        ? "-"
        : "";
  const plain = source
    ? html === undefined
    : !row ||
      row.continuation ||
      row.content.length > 500 ||
      row.kind === "context";
  return (
    <div
      className={`code-line ${row?.kind ?? "placeholder"}`}
      style={{ height, lineHeight: height + "px" }}
    >
      <span className="line-number" aria-hidden={source || undefined}>
        {row?.continuation ? "↳" : row?.number}
      </span>
      {!source && (
        <span className="line-symbol" aria-hidden="true">
          {marker}
        </span>
      )}
      {plain ? (
        <code>{row?.content}</code>
      ) : (
        <code
          className="hljs"
          dangerouslySetInnerHTML={{
            __html: source
              ? html!
              : highlightCode(row!.content, languageForPath(path)),
          }}
        />
      )}
      {!source && row?.no_newline && <span className="change-eof">∎</span>}
    </div>
  );
});

export function TextWindow({
  first,
  view,
  operation,
  options,
  onRefresh,
  source = false,
}: {
  first: Page;
  view: View;
  operation: Operation;
  options: RequestOptions;
  onRefresh: () => void;
  source?: boolean;
}) {
  const t = useTranslation();
  const viewport = useRef<HTMLDivElement>(null);
  const seed = first.view === view ? first : undefined;
  const pages = useRef(new Map<number, Page>(seed ? [[0, seed]] : []));
  const [meta, setMeta] = useState(seed);
  const [revision, redraw] = useState(0);
  const [highlights, setHighlights] = useState(new Map<number, string>());
  const [error, setError] = useState("");
  const [poll, setPoll] = useState(0);
  const [top, setTop] = useState(0);
  const [size, setSize] = useState({ height: 400, row: 21 });
  const visible = Math.ceil(size.height / size.row);
  const total = meta?.total_rows ?? 0;
  const height = Math.min(4_000_000, total * size.row);
  const maxTop = Math.max(0, height - size.height);
  const position = Math.min(top, maxTop);
  const logicalTop = maxTop
    ? (position / maxTop) * Math.max(0, total * size.row - size.height)
    : 0;
  const line = Math.floor(logicalTop / size.row);
  const start = Math.max(0, line - 6);
  const end = Math.min(total, line + visible + 6);
  const pageSize = first.page_size;
  const firstOffset = Math.floor(start / pageSize) * pageSize;
  const lastOffset = Math.floor(Math.max(start, end - 1) / pageSize) * pageSize;
  const pending =
    meta?.comparison_status === "pending" &&
    (view === "diff" || view === "full");
  useLayoutEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const measure = () => {
      const font = parseFloat(getComputedStyle(element).fontSize) || 14;
      setSize({
        height: element.clientHeight || 400,
        row: Math.max(18, Math.ceil(font * 1.65)),
      });
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!pending || error) return;
    const timer = setTimeout(() => setPoll((n) => n + 1), 500);
    return () => clearTimeout(timer);
  }, [pending, poll, error]);
  useEffect(() => {
    const controller = new AbortController();
    const cache = pages.current;
    const low = Math.max(0, firstOffset - pageSize);
    const high = total ? Math.min(total - 1, lastOffset + pageSize) : 0;
    for (const key of cache.keys())
      if (key < low || key > high) cache.delete(key);
    const load = async (offset: number) => {
      if (cache.has(offset) && !(pending && poll && offset === 0)) return;
      try {
        const result = await request(operation, {
          ...options,
          signal: controller.signal,
          query: {
            ...options.query,
            document_id: first.document_id,
            ...(source ? {} : { view }),
            offset,
          },
        });
        if (controller.signal.aborted) return;
        const page = result.data?.page;
        if (
          page?.document_id !== first.document_id ||
          page.view !== view ||
          page.offset !== offset
        )
          throw new Error("The saved comparison expired. Reopen the file.");
        cache.set(offset, page);
        setMeta(page);
        redraw((n) => n + 1);
      } catch (failure) {
        if (!controller.signal.aborted)
          setError(
            failure instanceof Error ? failure.message : String(failure),
          );
      }
    };
    for (let offset = low; offset <= high; offset += pageSize)
      void load(offset);
    return () => controller.abort();
  }, [
    first.document_id,
    operation,
    options,
    view,
    total,
    pageSize,
    firstOffset,
    lastOffset,
    poll,
    pending,
    source,
  ]);
  const path = String(options.query?.path ?? "");
  useEffect(() => {
    if (!source) return;
    let active = true;
    const cache = pages.current;
    const first = cache.has(firstOffset - pageSize)
      ? firstOffset - pageSize
      : firstOffset;
    const rows: Row[] = [];
    for (
      let offset = first;
      offset <= lastOffset + pageSize;
      offset += pageSize
    ) {
      const page = cache.get(offset);
      if (!page) break;
      rows.push(...page.rows);
    }
    if (!rows.length) return;
    void highlightFileLines(rows.map((row) => row.content).join("\n"), path)
      .then((lines) => {
        if (active)
          setHighlights(
            new Map(lines.map((html, index) => [first + index, html])),
          );
      })
      .catch(() => {
        // Rows remain readable when optional syntax highlighting cannot be loaded.
      });
    return () => {
      active = false;
    };
  }, [source, revision, firstOffset, lastOffset, pageSize, path]);
  const problem =
    meta?.comparison_status === "unavailable" &&
    (view === "diff" || view === "full");
  return (
    <>
      {error && (
        <div className="change-preview-notice" role="alert">
          {t(error)} <Button onClick={onRefresh}>{t("Reload file")}</Button>
        </div>
      )}
      {(!meta || pending || problem || (!total && !error)) && (
        <p className="change-preview-notice" role="status">
          {t(
            !meta
              ? "Loading diff…"
              : pending
                ? "Comparing files. Both versions are available."
                : problem
                  ? "This comparison is too complex. Both versions are available."
                  : "No lines in this view.",
          )}
        </p>
      )}
      <div
        className={`diff-code change-text-window${source ? " workspace-source-view" : ""}`}
        style={
          source
            ? ({
                "--source-line-digits": Math.max(3, String(total).length),
              } as CSSProperties)
            : undefined
        }
        ref={viewport}
        role="region"
        aria-label={t("File contents")}
        tabIndex={0}
        onScroll={(event) => setTop(event.currentTarget.scrollTop)}
        onKeyDown={(event) => {
          if (event.key !== "Home" && event.key !== "End") return;
          event.preventDefault();
          const next = event.key === "End" ? maxTop : 0;
          event.currentTarget.scrollTop = next;
          setTop(next);
        }}
      >
        <div className="change-text-spacer" style={{ height }}>
          <div
            className="change-text-rows"
            data-no-i18n
            style={{ top: position + start * size.row - logicalTop }}
          >
            {Array.from({ length: end - start }, (_, i) => {
              const index = start + i;
              const offset = Math.floor(index / pageSize) * pageSize;
              return (
                <TextRow
                  key={index}
                  row={pages.current.get(offset)?.rows[index - offset]}
                  path={path}
                  height={size.row}
                  source={source}
                  html={highlights.get(index)}
                />
              );
            })}
          </div>
        </div>
      </div>
    </>
  );
}
