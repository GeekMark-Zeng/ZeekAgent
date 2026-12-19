import {
  memo,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { request, type RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import type { Schemas } from "../../../../../packages/client-sdk/generated/models";
import { highlightFileLines } from "../../code-format";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Button } from "../../../../../packages/design-system/ui";
import "./changes-panel.css";

type Page = Schemas["ChangeTextPage"];
type Row = Schemas["ChangeTextRow"];
type Operation =
  "getWorkspaceGitDiff" | "getRunChangeDiff" | "getWorkspacePreview";
// Source-only previews have no review controls or change markers.
const TextRow = memo(function TextRow({
  row,
  height,
  html,
}: {
  row?: Row;
  height: number;
  html?: string;
}) {
  return (
    <div
      className={`code-line ${row?.kind ?? "placeholder"}`}
      style={{ height, lineHeight: height + "px" }}
    >
      <span className="line-number" aria-hidden="true">
        {row?.continuation ? "↳" : row?.number}
      </span>
      {html === undefined ? (
        <code>{row?.content}</code>
      ) : (
        <code
          className="hljs"
          dangerouslySetInnerHTML={{ __html: html }}
        />
      )}
    </div>
  );
});

export function TextWindow({
  first,
  operation,
  options,
  onRefresh,
}: {
  first: Page;
  operation: Operation;
  options: RequestOptions;
  onRefresh: () => void;
}) {
  const t = useTranslation();
  const viewport = useRef<HTMLDivElement>(null);
  const view = first.view;
  const pages = useRef(new Map<number, Page>([[0, first]]));
  const [revision, redraw] = useState(0);
  const [highlights, setHighlights] = useState(new Map<number, string>());
  const [error, setError] = useState("");
  const [top, setTop] = useState(0);
  const [size, setSize] = useState({ height: 400, row: 21 });
  const visible = Math.ceil(size.height / size.row);
  const total = first.total_rows;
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
    const controller = new AbortController();
    const cache = pages.current;
    const low = Math.max(0, firstOffset - pageSize);
    const high = total ? Math.min(total - 1, lastOffset + pageSize) : 0;
    for (const key of cache.keys())
      if (key < low || key > high) cache.delete(key);
    const load = async (offset: number) => {
      if (cache.has(offset)) return;
      try {
        const result = await request(operation, {
          ...options,
          signal: controller.signal,
          query: {
            ...options.query,
            document_id: first.document_id,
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
  ]);
  const path = String(options.query?.path ?? "");
  useEffect(() => {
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
  }, [revision, firstOffset, lastOffset, pageSize, path]);
  return (
    <>
      {error && (
        <div className="change-preview-notice" role="alert">
          {t(error)} <Button onClick={onRefresh}>{t("Reload file")}</Button>
        </div>
      )}
      {!total && !error && <p className="change-preview-notice" role="status">{t("No lines in this view.")}</p>}
      <div
        className="diff-code change-text-window workspace-source-view"
        style={{ "--source-line-digits": Math.max(3, String(total).length) } as CSSProperties}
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
                  height={size.row}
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
