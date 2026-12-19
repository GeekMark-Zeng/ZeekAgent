import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type Ref,
  type UIEvent,
} from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { ReviewLine, type LineOptions, type Match } from "./ReviewLine";
import { isComparison, type DiffPage, type DiffRow, type ReviewLayout } from "../../../../../packages/client-core/changes/review-layout";
import type { ReviewPages } from "./review-document";

export interface ViewportActions {
  focus: () => void;
  go: (index: number) => void;
  top: () => number;
}

// Only measured, wrapped rows need an exception to the fixed row height.
function geometry(count: number, line: number, viewport: number, sizes: Map<number, number>) {
  const indices = [...sizes.keys()].sort((a, b) => a - b);
  const extra = [0];
  for (const i of indices) extra.push(extra.at(-1)! + sizes.get(i)! - line);
  function y(index: number) {
    let lo = 0,
      hi = indices.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (indices[mid] < index) lo = mid + 1;
      else hi = mid;
    }
    return index * line + extra[lo];
  }
  const total = y(count);
  const height = Math.min(total, 4_000_000);
  const limit = Math.max(0, height - viewport);
  const scale = limit > 0 ? (total - viewport) / limit : 1;
  function row(offset: number) {
    let lo = 0,
      hi = count;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (y(mid + 1) <= offset) lo = mid + 1;
      else hi = mid;
    }
    return Math.min(lo, Math.max(0, count - 1));
  }
  return { y, row, height, scale, limit };
}

function useVisibleRows(pages: ReviewPages, offsets: string, reportError: (error: string) => void) {
  const [loaded, setLoaded] = useState<Map<number, DiffPage>>(new Map());
  useEffect(() => {
    let disposed = false;
    const keys = offsets ? offsets.split(",").map(Number) : [];
    if (!keys.length) return;
    void Promise.all(keys.map((offset) => pages.read(offset)))
      .then((results) => {
        if (!disposed) setLoaded(new Map(results.map((page) => [page.offset, page])));
      })
      .catch((error) => {
        if (!disposed) reportError(error instanceof Error ? error.message : String(error));
      });
    return () => {
      disposed = true;
    };
  }, [pages, offsets, reportError]);
  return (i: number | undefined): DiffRow | undefined => {
    if (i === undefined) return;
    const offset = pages.offset(i);
    return (loaded.get(offset) ?? pages.get(offset))?.rows[i - offset];
  };
}

export function ReviewViewport({
  actions,
  layout,
  pages,
  path,
  settings,
  active,
  hit,
  expand,
  reportError,
  onScrollRow,
}: {
  actions: Ref<ViewportActions>;
  layout: ReviewLayout;
  pages: ReviewPages;
  path: string;
  settings: LineOptions & { sync: boolean };
  active?: number;
  hit?: Match;
  expand?: (index: number) => void;
  reportError: (value: string) => void;
  onScrollRow: (row: number) => void;
}) {
  const t = useTranslation();
  const primary = useRef<HTMLDivElement>(null);
  const secondary = useRef<HTMLDivElement>(null);
  const horizontal = useRef(new WeakMap<HTMLElement, number>());
  const [size, setSize] = useState({ width: 0, height: 400, line: 21 });
  const [top, setTop] = useState(0);
  const [measurements, measure] = useState(new Map<number, number>());
  const dims = useMemo(
    () => geometry(layout.length, size.line, size.height, measurements),
    [layout.length, size, measurements],
  );
  const scroll = Math.min(top, dims.limit);
  const logical = scroll * dims.scale;
  const first = dims.row(logical);
  const start = Math.max(0, first - 6);
  const end = Math.min(layout.length, dims.row(logical + size.height) + 8);
  const lines = Array.from({ length: end - start }, (_, i) => layout.position(start + i));
  const wanted = new Set<number>();
  for (const line of lines) {
    wanted.add(pages.offset(line.primary));
    if ((layout.split || settings.highlight || line.ignored) && line.partner !== undefined)
      wanted.add(pages.offset(line.partner));
    if (layout.split && line.before !== undefined) wanted.add(pages.offset(line.before));
  }
  const read = useVisibleRows(pages, [...wanted].join(","), reportError);
  const go = useCallback(
    (index: number) => {
      const target = Math.min(dims.limit, dims.y(Math.max(0, index)) / dims.scale);
      if (primary.current) primary.current.scrollTop = target;
      if (secondary.current) secondary.current.scrollTop = target;
      setTop(target);
    },
    [dims],
  );
  useImperativeHandle(
    actions,
    () => ({
      focus: () => primary.current?.focus(),
      go,
      top: () => first,
    }),
    [first, go],
  );

  useLayoutEffect(() => {
    const pane = primary.current!;
    const resize = () => {
      const sample = pane.querySelector(".code-line") ?? pane;
      const font = parseFloat(getComputedStyle(sample).fontSize) || 13;
      const height = Math.min(pane.clientHeight || 400, secondary.current?.clientHeight || Infinity);
      const line = Math.max(18, Math.ceil(font * 1.65));
      const width = pane.clientWidth;
      setSize((previous) =>
        previous.height === height && previous.line === line && previous.width === width
          ? previous
          : { width, height, line },
      );
    };
    resize();
    if (!window.ResizeObserver) return;
    const observer = new ResizeObserver(resize);
    observer.observe(pane);
    if (secondary.current) observer.observe(secondary.current);
    return () => observer.disconnect();
  }, [layout.split]);

  const previous = useRef({ layout, size, settings, dims });
  const reflowing = useRef(false);
  const followEnd = useRef(false);
  useLayoutEffect(() => {
    if (!followEnd.current) return;
    followEnd.current = false;
    if (primary.current) primary.current.scrollTop = dims.limit;
    if (secondary.current) secondary.current.scrollTop = dims.limit;
  }, [dims]);
  useLayoutEffect(() => {
    const prior = previous.current;
    previous.current = { layout, size, settings, dims };
    if (
      prior.layout === layout &&
      prior.size.width === size.width &&
      prior.size.line === size.line &&
      prior.settings.wrap === settings.wrap &&
      prior.settings.numbers === settings.numbers &&
      prior.settings.spaces === settings.spaces
    )
      return;
    // The scroll offset still belongs to the old row height, including the estimated height
    // used before measuring a newly opened view. Resolve the source row before changing units.
    const priorFirst = prior.dims.row(Math.min(top, prior.dims.limit) * prior.dims.scale);
    const raw = prior.layout.length ? prior.layout.position(priorFirst).primary : 0;
    const anchor = layout.project(raw);
    if (measurements.size) measure(new Map());
    const next = geometry(layout.length, size.line, size.height, new Map());
    const target = Math.min(next.limit, next.y(anchor) / next.scale);
    reflowing.current = target !== top || measurements.size > 0;
    if (primary.current) primary.current.scrollTop = target;
    if (secondary.current) secondary.current.scrollTop = target;
    setTop(target);
  }, [layout, settings, size, dims, top, measurements]);

  useLayoutEffect(() => {
    if (reflowing.current) {
      reflowing.current = false;
      return;
    }
    if (!settings.wrap || !primary.current || !size.width) return;
    const heights = new Map<number, number>();
    for (const pane of [primary.current, secondary.current]) {
      if (!pane) continue;
      for (const line of pane.querySelectorAll<HTMLElement>(".review-line")) {
        const id = Number(line.dataset.index);
        heights.set(id, Math.max(heights.get(id) ?? size.line, line.offsetHeight));
      }
    }
    let next: Map<number, number> | undefined;
    for (const [id, height] of heights) {
      if (height > (measurements.get(id) ?? size.line)) {
        next ??= new Map(measurements);
        next.set(id, height);
      }
    }
    if (!next) return;
    const updated = geometry(layout.length, size.line, size.height, next);
    followEnd.current = dims.limit > 0 && scroll >= dims.limit - 1;
    const target = followEnd.current
      ? updated.limit
      : Math.min(updated.limit, (logical + updated.y(first) - dims.y(first)) / updated.scale);
    measure(next);
    primary.current.scrollTop = target;
    if (secondary.current) secondary.current.scrollTop = target;
    setTop(target);
  });

  useLayoutEffect(() => {
    if (!hit) return;
    for (const pane of [primary.current, secondary.current]) {
      const mark = pane?.querySelector(".review-match");
      if (!mark || !pane) continue;
      const at = mark.getBoundingClientRect();
      const frame = pane.getBoundingClientRect();
      if (at.left < frame.left + 96 || at.right > frame.right)
        pane.scrollLeft += at.left - frame.left - frame.width / 2;
    }
  }, [hit, read]);

  function scrolled(event: UIEvent<HTMLDivElement>) {
    const element = event.currentTarget;
    const peer = element === primary.current ? secondary.current : primary.current;
    if (peer) {
      if (Math.abs(peer.scrollTop - element.scrollTop) > 0.5) peer.scrollTop = element.scrollTop;
      // A shorter side may clamp the requested position. Do not echo the clamp back to the reader.
      if (settings.sync && horizontal.current.get(element) !== element.scrollLeft) {
        horizontal.current.set(element, element.scrollLeft);
        peer.scrollLeft = element.scrollLeft;
        horizontal.current.set(peer, peer.scrollLeft);
      }
    }
    if (Math.abs(element.scrollTop - scroll) > 0.5) {
      setTop(element.scrollTop);
      onScrollRow(dims.row(element.scrollTop * dims.scale));
    }
  }

  function pane(side: "left" | "right" | "unified" | "source") {
    const label = side === "left" ? "Before change" : side === "right" ? "After change" : "File contents";
    return (
      <div className="review-pane">
        {layout.split && <div className="review-caption">{t(label)}</div>}
        <div
          ref={side === "right" ? secondary : primary}
          role="region"
          aria-label={t(label)}
          tabIndex={0}
          className="diff-code change-text-window"
          onScroll={scrolled}
          onKeyDown={(event) => {
            if (event.key !== "Home" && event.key !== "End") return;
            event.preventDefault();
            const target = event.key === "End" ? layout.length : 0;
            go(target);
            onScrollRow(target);
          }}
        >
          <div className="change-text-spacer" style={{ height: dims.height }}>
            <div className="change-text-rows" data-no-i18n style={{ top: scroll + dims.y(start) - logical }}>
              {lines.map((line, i) => {
                const index = start + i;
                const raw = side === "left" ? line.before : side === "right" ? line.after : line.primary;
                const other = side === "left" ? line.after : line.partner;
                return (
                  <ReviewLine
                    key={index}
                    index={index}
                    row={read(raw)}
                    empty={raw === undefined}
                    partner={line.shared || raw === other ? undefined : read(other)}
                    settings={settings}
                    side={side}
                    path={path}
                    oldDelta={line.oldDelta}
                    ignored={line.ignored}
                    active={active !== undefined && active === line.change}
                    height={settings.wrap ? (measurements.get(index) ?? size.line) : size.line}
                    expand={expand}
                    hit={hit?.row === raw ? hit : raw === undefined ? undefined : hit?.continuation?.get(raw)}
                  />
                );
              })}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const style = {
    "--review-height": size.line + "px",
    "--review-digits": Math.max(
      3,
      ...lines.map((line) => {
        const number = read(line.primary)?.number ?? 0;
        const old = line.shared ? number + line.oldDelta : (read(line.before)?.number ?? 0);
        return String(Math.max(number, old)).length;
      }),
    ),
  } as CSSProperties;
  return (
    <div
      className={`review-viewport${layout.split ? " split" : ""}${settings.wrap ? " review-wrapped" : ""}`}
      style={style}
    >
      {layout.split ? (
        <>
          {pane("left")}
          {pane("right")}
        </>
      ) : (
        pane(isComparison(pages.view) ? "unified" : "source")
      )}
    </div>
  );
}
