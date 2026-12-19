import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Button } from "../../../../../packages/design-system/ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { ReviewPages, type DiffOperation } from "./review-document";
import {
  isComparison,
  pageRanges,
  reviewLayout,
  type ChangeRange,
  type DiffPage,
  type DiffView,
} from "../../../../../packages/client-core/changes/review-layout";
import { ReviewFind } from "./ReviewFind";
import type { Match } from "./ReviewLine";
import { ReviewViewport, type ViewportActions } from "./ReviewViewport";
import {
  loadDisplay,
  ReviewToolbar,
  saveDisplay,
  type DisplaySettings,
  type ReviewTool,
} from "./ReviewToolbar";
import "./diff-review.css";

function useReview(pages: ReviewPages, ignore: boolean, needIndex: boolean) {
  const [result, setResult] = useState<{ owner: ReviewPages; page: DiffPage }>();
  const [failure, setFailure] = useState<{ owner: ReviewPages; message: string }>();
  const [index, setIndex] = useState<{ owner: ReviewPages; ranges: ChangeRange[]; ignore: boolean }>();
  const reportError = useCallback((message: string) => setFailure({ owner: pages, message }), [pages]);
  const meta = result?.owner === pages ? result.page : pages.seed;
  const error = failure?.owner === pages ? failure.message : undefined;
  const comparing = isComparison(pages.view);
  const pending = comparing && meta?.comparison_status === "pending";
  const unavailable = comparing && meta?.comparison_status === "unavailable";
  const initial = useMemo(
    () => (meta && !pending && !unavailable ? pageRanges(meta) : undefined),
    [meta, pending, unavailable],
  );
  const segmented = initial?.some(
    (r) => r.removed && r.added && (r.removed !== r.oldLines || r.added !== r.newLines),
  );
  const ranges =
    index?.owner === pages && index.ignore === ignore
      ? index.ranges
      : ignore || (needIndex && segmented)
        ? undefined
        : initial;
  const indexing = !!meta && !error && !pending && !unavailable && !ranges && needIndex;
  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    function read() {
      void pages
        .read(0)
        .then((page) => {
          if (disposed) return;
          setResult({ owner: pages, page });
          if (comparing && page.comparison_status === "pending") timer = setTimeout(read, 500);
        })
        .catch((error) => {
          if (!disposed) reportError(error instanceof Error ? error.message : String(error));
        });
    }
    if (!pages.seed) read();
    else if (comparing && pages.seed.comparison_status === "pending") timer = setTimeout(read, 500);
    return () => {
      disposed = true;
      clearTimeout(timer);
      pages.close();
    };
  }, [pages, comparing, reportError]);

  useEffect(() => {
    if (!indexing || !meta) return;
    const controller = new AbortController();
    const { signal } = controller;
    void pages
      .index(meta, signal)
      .then(async (ranges) => {
        const next = await pages.align(ranges, ignore, signal);
        if (!signal.aborted) setIndex({ owner: pages, ranges: next, ignore });
      })
      .catch((error) => {
        if (!signal.aborted) reportError(error instanceof Error ? error.message : String(error));
      });
    return () => controller.abort();
  }, [indexing, ignore, pages, meta, reportError]);

  return { meta, pending, unavailable, error, reportError, ranges, indexing };
}

export function DiffReview({
  first,
  operation,
  options,
  onRefresh,
}: {
  first: DiffPage;
  operation: DiffOperation;
  options: RequestOptions;
  onRefresh: () => void;
}) {
  const t = useTranslation();
  const root = useRef<HTMLDivElement>(null);
  const viewport = useRef<ViewportActions>(null);
  const [settings, setSettings] = useState(loadDisplay);
  const [view, setView] = useState<DiffView>(first.view);
  const [tool, setTool] = useState<ReviewTool>();
  const [hit, setHit] = useState<Match>();
  const [expanded, setExpanded] = useState(false);
  const visible = usePanelVisible();
  const [active, setActive] = useState<number>();
  const [seek, setSeek] = useState<number>();
  const anchor = useRef<{ hunk: number; distance: number } | undefined>(undefined);
  const legacy = !first.document_id;
  const path = String(options.query?.path ?? "");
  const pages = useMemo(
    () => new ReviewPages(first, view, operation, options),
    [first, view, operation, options],
  );
  const comparing = isComparison(view);
  const ignore = comparing && settings.ignore;
  const split = comparing && settings.split;
  const { meta, pending, unavailable, error, reportError, ranges, indexing } = useReview(
    pages,
    ignore,
    split || ignore || seek !== undefined,
  );
  const layout = useMemo(
    () => reviewLayout(meta?.total_rows ?? 0, ranges ?? [], split && !!ranges, view === "full"),
    [meta, ranges, split, view],
  );
  const ready = !!meta && !pending && !indexing && !unavailable && !error;

  function toggle(key: keyof DisplaySettings) {
    const updated = { ...settings, [key]: !settings[key] };
    if (key === "ignore") {
      setHit(undefined);
      setActive(undefined);
    }
    saveDisplay(updated);
    setSettings(updated);
  }
  function changeView(next: DiffView, index = viewport.current?.top() ?? 0) {
    if (next === view) return;
    anchor.current = undefined;
    if (isComparison(next) && comparing && layout.changes.length) {
      const following = layout.changes.findIndex((change) => change >= index);
      const hunk = following < 0 ? layout.changes.length - 1 : following;
      anchor.current = { hunk, distance: index - layout.changes[hunk] };
    }
    setActive(undefined);
    setSeek(undefined);
    setHit(undefined);
    setView(next);
  }
  useLayoutEffect(() => {
    if (!anchor.current || !ready) return;
    const { hunk, distance } = anchor.current;
    anchor.current = undefined;
    const start = layout.changes[hunk];
    if (start !== undefined) viewport.current?.go(Math.max(0, start + distance));
  }, [layout, ready]);
  function navigate(direction: number) {
    if (!ranges) {
      setSeek(direction);
      return;
    }
    const changes = layout.changes;
    if (!changes.length) return;
    const top = viewport.current?.top() ?? 0;
    let index = changes.findIndex((change) => change >= top);
    if (index < 0) index = changes.length;
    if (active !== undefined) index = active + direction;
    else if (direction < 0) index--;
    const selected = (index + changes.length) % changes.length;
    setActive(selected);
    viewport.current?.go(Math.max(0, changes[selected] - 3));
  }
  useEffect(() => {
    if (!ready || !ranges || seek === undefined) return;
    setSeek(undefined);
    navigate(seek);
  }, [ready, ranges, seek]);

  function openTool(next: ReviewTool) {
    const allChanged =
      meta &&
      ranges &&
      ranges.reduce((sum, range) => sum + range.added + range.removed, 0) === meta.total_rows;
    if (
      !legacy &&
      view === "diff" &&
      !allChanged &&
      (!meta || meta.total_rows > meta.rows.length || meta.rows.some((row) => row.kind === "context"))
    ) {
      changeView("full");
    }
    setTool(next);
    setHit(undefined);
    root.current?.querySelector<HTMLInputElement>(".review-find input")?.select();
  }
  function closeTool() {
    setTool(undefined);
    setHit(undefined);
    viewport.current?.focus();
  }

  useLayoutEffect(() => {
    const element = root.current;
    if (!expanded || !element) return;
    if (!visible) {
      setExpanded(false);
      return;
    }
    if (typeof element.showPopover === "function") {
      element.popover = "manual";
      element.showPopover();
    }
    viewport.current?.focus();
    return () => {
      if (element.hidePopover && element.matches(":popover-open")) element.hidePopover();
      element.removeAttribute("popover");
    };
  }, [expanded, visible]);

  const notice = !meta
    ? "Loading diff…"
    : pending
      ? "Comparing files. Both versions are available."
      : unavailable
        ? "This comparison is too complex. Both versions are available."
        : indexing
          ? "Preparing comparison…"
          : !layout.length
            ? ignore && meta.total_rows
              ? "Only whitespace changes remain."
              : "No lines in this view."
            : "";
  return (
    <div
      ref={root}
      className={`diff-review${expanded ? " maximized" : ""}`}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing || event.defaultPrevented) return;
        const key = event.key.toLowerCase();
        if ((event.ctrlKey || event.metaKey) && (key === "f" || key === "g")) {
          openTool(key === "f" ? "find" : "line");
        } else if (key === "f7" && comparing && ready) {
          navigate(event.shiftKey ? -1 : 1);
        } else if (key === "escape" && tool) closeTool();
        else if (key === "escape" && expanded) setExpanded(false);
        else return;
        event.stopPropagation();
        event.preventDefault();
      }}
    >
      <ReviewToolbar
        path={path}
        view={view}
        settings={settings}
        toggle={toggle}
        setView={(next) => changeView(next)}
        legacy={legacy}
        previous={() => navigate(-1)}
        next={() => navigate(1)}
        openTool={openTool}
        count={ranges ? layout.changes.length : undefined}
        current={active}
        expanded={expanded}
        maximize={() => setExpanded(!expanded)}
        busy={pending || !meta || indexing}
        unavailable={unavailable}
      />
      {tool && (
        <ReviewFind
          key={tool}
          tool={tool}
          pages={pages}
          layout={layout}
          ready={ready}
          hit={hit}
          close={closeTool}
          reportError={reportError}
          reveal={(match) => {
            setHit(match);
            if (match) viewport.current?.go(Math.max(0, layout.project(match.row) - 3));
          }}
        />
      )}
      {ignore && (
        <button type="button" className="review-filter" onClick={() => toggle("ignore")}>
          {t("Ignoring whitespace")} ×
        </button>
      )}
      {error ? (
        <div className="change-preview-notice" role="alert">
          {t(error)} <Button onClick={onRefresh}>{t("Reload file")}</Button>
        </div>
      ) : notice ? (
        <p className="change-preview-notice" role="status">
          {t(notice)}
        </p>
      ) : null}
      {ready && !!layout.length && (
        <ReviewViewport
          key={view}
          actions={viewport}
          layout={layout}
          pages={pages}
          settings={settings}
          path={path}
          active={active}
          hit={hit}
          reportError={reportError}
          onScrollRow={() => setActive(undefined)}
          expand={!legacy && view === "diff" ? (index) => changeView("full", index) : undefined}
        />
      )}
    </div>
  );
}
