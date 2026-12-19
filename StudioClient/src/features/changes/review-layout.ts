import type { Schemas } from "../../../packages/client-sdk/generated/models";

export type DiffPage = Schemas["ChangeTextPage"];
export type DiffRow = Schemas["ChangeTextRow"] & { oldNumber?: number };
export type DiffView = DiffPage["view"];
export interface RowPair {
  before: number;
  after: number;
  removed: number;
  added: number;
  ignored: boolean;
}

export type ChangeRange = {
  start: number;
  removed: number;
  added: number;
  oldLines: number;
  newLines: number;
  pairs?: RowPair[];
};

export const isComparison = (view: DiffView) => view === "diff" || view === "full";

// Single-page and older comparisons have the same ordering as unified patches.
// Keep the open range between pages so a replacement can span multiple reads.
export function collectRanges(result: ChangeRange[], page: DiffPage) {
  page.rows.forEach((row, i) => {
    if (row.kind !== "added" && row.kind !== "removed") return;
    const index = page.offset + i;
    let last = result.at(-1);
    if (!last || last.start + last.removed + last.added !== index || (row.kind === "removed" && last.added)) {
      last = { start: index, removed: 0, added: 0, oldLines: 0, newLines: 0 };
      result.push(last);
    }
    last[row.kind]++;
    if (!row.continuation) {
      if (row.kind === "removed") last.oldLines++;
      else last.newLines++;
    }
  });
}

export function pageRanges(page: DiffPage): ChangeRange[] | undefined {
  if (!isComparison(page.view)) return [];
  if (page.total_rows === page.rows.length) {
    const result: ChangeRange[] = [];
    collectRanges(result, page);
    return result;
  }
  if (!page.change_spans) return;
  const result: ChangeRange[] = [];
  let end = 0;
  for (const span of page.change_spans) {
    const [start, removed, added, oldLines, newLines] = span;
    if (
      span.length !== 5 ||
      !span.every((n) => Number.isSafeInteger(n) && n >= 0) ||
      start < end ||
      !(removed + added) ||
      oldLines > removed ||
      newLines > added
    )
      return;
    end = start + removed + added;
    if (end > page.total_rows) return;
    result.push({ start, removed, added, oldLines, newLines });
  }
  return result;
}

interface Segment {
  start: number;
  oldDelta: number;
  before: number;
  after: number;
  removed: number;
  added: number;
  shared?: boolean;
  ignored?: boolean;
  change?: number;
}
interface Location {
  start: number;
  target: number;
  hidden?: boolean;
}

function lastAt<T extends { start: number }>(items: T[], target: number) {
  let low = 0;
  let high = items.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (items[middle].start <= target) low = middle + 1;
    else high = middle;
  }
  return items[Math.max(0, low - 1)];
}

/** Translate between immutable source offsets and the currently displayed rows in either direction. */
export function reviewLayout(total: number, ranges: ChangeRange[], split: boolean, full: boolean) {
  const segments: Segment[] = [];
  const locations: Location[] = [];
  const changes: number[] = [];
  let start = 0;
  let offset = 0;
  let oldDelta = 0;
  const equal = (until: number) => {
    if (until <= offset) return;
    segments.push({ start, oldDelta, before: offset, after: offset, added: 0, removed: 0, shared: true });
    locations.push({ start: offset, target: start });
    start += until - offset;
    offset = until;
  };
  for (const range of ranges) {
    equal(range.start);
    const pairs = range.pairs ?? [
      {
        before: offset,
        after: offset + range.removed,
        removed: range.removed,
        added: range.added,
        ignored: false,
      },
    ];
    const right: Location[] = [];
    let change: number | undefined;
    for (const pair of pairs) {
      const { before, after, removed, added, ignored } = pair;
      if (!ignored && change === undefined) {
        change = changes.length;
        changes.push(start);
      }
      const hidden = ignored && !full;
      if (removed) locations.push({ start: before, target: start, hidden });
      if (added) right.push({ start: after, target: start + (split || ignored ? 0 : removed), hidden });
      if (hidden || (ignored && !added)) continue;
      segments.push({ ...pair, start, oldDelta, change: ignored ? undefined : change });
      if (ignored) start += added;
      else start += split ? Math.max(removed, added) : removed + added;
    }
    for (const item of right) locations.push(item);
    offset += range.removed + range.added;
    oldDelta += range.oldLines - range.newLines;
  }
  equal(total);
  const length = start;
  function project(raw: number) {
    if (!length) return 0;
    const source = lastAt(locations, raw);
    return Math.min(length - 1, source.target + (source.hidden ? 0 : raw - source.start));
  }
  function position(index: number) {
    const segment = lastAt(segments, index);
    const { start, oldDelta, removed, added, shared, change, ignored } = segment;
    const i = index - start;
    if (shared) {
      const primary = segment.before + i;
      return { before: primary, after: primary, primary, oldDelta, shared };
    }
    const leftFirst = !ignored && !split && i < removed;
    const pair = !ignored && !split && !leftFirst ? i - removed : i;
    const before = pair < removed ? segment.before + pair : undefined;
    const after = pair < added ? segment.after + pair : undefined;
    const primary = leftFirst ? before! : (after ?? before!);
    return {
      before,
      after,
      primary,
      partner: primary === before ? after : before,
      oldDelta,
      change,
      ignored,
    };
  }
  return { length, changes, project, position, split };
}

export type ReviewLayout = ReturnType<typeof reviewLayout>;
