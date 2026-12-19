import { request, type RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import {
  collectRanges,
  isComparison,
  pageRanges,
  type ChangeRange,
  type DiffPage,
  type RowPair,
  type DiffRow,
  type DiffView,
} from "../../../../../packages/client-core/changes/review-layout";
import { unifiedDiffLines } from "../../../../../packages/client-core/changes/unified-diff";

export type DiffOperation = "getRunChangeDiff" | "getWorkspaceGitDiff";

export function patchPage(diff: string): DiffPage {
  const rows = unifiedDiffLines(diff).map(({ kind, number, oldNumber, content }) => ({
    kind,
    number,
    oldNumber,
    content: kind === "context" ? content : content.slice(1),
  }));
  return {
    rows,
    view: "diff",
    comparison_status: "ready",
    total_rows: rows.length,
    offset: 0,
    page_size: rows.length,
    document_id: "",
  };
}

/** One cache per immutable document and view. Navigation and search share in-flight page reads. */
export class ReviewPages {
  private readonly pages = new Map<number, DiffPage>();
  private readonly pending = new Map<number, Promise<DiffPage>>();
  private controller = new AbortController();
  readonly size: number;
  readonly seed: DiffPage | undefined;

  constructor(
    private readonly first: DiffPage,
    readonly view: DiffView,
    private readonly operation: DiffOperation,
    private readonly options: RequestOptions,
  ) {
    this.size = Math.max(1, first.page_size);
    if (first.view === view) {
      this.seed = first;
      if (first.comparison_status !== "pending") this.pages.set(0, first);
    }
  }

  close() {
    this.controller.abort();
    this.pending.clear();
    this.controller = new AbortController();
  }

  offset(index: number) {
    return index - (index % this.size);
  }

  get(offset: number) {
    return this.pages.get(offset);
  }

  async read(offset: number): Promise<DiffPage> {
    const saved = this.pages.get(offset);
    if (saved) {
      this.pages.delete(offset);
      this.pages.set(offset, saved);
      return saved;
    }
    const existing = this.pending.get(offset);
    if (existing) return existing;
    const { signal } = this.controller;
    const load = request(this.operation, {
      ...this.options,
      signal,
      query: { ...this.options.query, document_id: this.first.document_id, view: this.view, offset },
    })
      .then((result) => {
        signal.throwIfAborted();
        const page = result.data?.page;
        if (
          !page ||
          page.document_id !== this.first.document_id ||
          page.view !== this.view ||
          page.page_size !== this.size ||
          page.offset !== offset ||
          page.rows.length !== Math.min(this.size, Math.max(0, page.total_rows - offset))
        ) {
          throw new Error("The saved comparison expired. Reopen the file.");
        }
        if (page.comparison_status !== "pending" || !isComparison(this.view)) {
          this.pages.set(offset, page);
          if (this.pages.size > 16) this.pages.delete(this.pages.keys().next().value!);
        }
        return page;
      })
      .finally(() => {
        if (!signal.aborted) this.pending.delete(offset);
      });
    this.pending.set(offset, load);
    return load;
  }

  async row(index: number) {
    const offset = this.offset(index);
    const page = this.pages.get(offset) ?? (await this.read(offset));
    return page.rows[index - offset];
  }

  async index(first: DiffPage, signal: AbortSignal): Promise<ChangeRange[]> {
    const ready = pageRanges(first);
    if (ready) return ready;
    const ranges: ChangeRange[] = [];
    collectRanges(ranges, first);
    for (let i = this.size; i < first.total_rows; i += this.size) {
      signal.throwIfAborted();
      collectRanges(ranges, await this.read(i));
    }
    return ranges;
  }

  async align(ranges: ChangeRange[], ignore: boolean, signal: AbortSignal) {
    const result: ChangeRange[] = [];
    for (const range of ranges) {
      const { start, removed, added, oldLines, newLines } = range;
      const segmented = removed !== oldLines || added !== newLines;
      if (!ignore && (!segmented || !removed || !added)) {
        result.push(range);
        continue;
      }
      const pairs: RowPair[] = [];
      const middle = start + removed;
      const end = middle + added;
      let before = start;
      let after = middle;
      const fragments = async (index: number, limit: number) => {
        if (index >= limit) return 0;
        if (!segmented) return 1;
        let count = 1;
        while (index + count < limit) {
          signal.throwIfAborted();
          if (!(await this.row(index + count)).continuation) break;
          count++;
        }
        return count;
      };
      while (before < middle || after < end) {
        signal.throwIfAborted();
        const left = await fragments(before, middle);
        const right = await fragments(after, end);
        let ignored = false;
        // Compare only complete source lines, never independent pieces of a long line.
        if (ignore && left <= 1 && right <= 1) {
          const a = left ? await this.row(before) : undefined;
          const b = right ? await this.row(after) : undefined;
          ignored =
            (a?.content ?? "").replace(/\s+/gu, "") === (b?.content ?? "").replace(/\s+/gu, "") &&
            !!a?.no_newline === !!b?.no_newline;
        }
        const previous = pairs.at(-1);
        if (!segmented && previous && previous.ignored === ignored) {
          previous.removed += left;
          previous.added += right;
        } else {
          pairs.push({ before, after, removed: left, added: right, ignored });
        }
        before += left;
        after += right;
      }
      result.push({ ...range, pairs });
    }
    return result;
  }

  /** Source line numbers are monotonic after skipping the opposite side of each replacement. */
  async findLine(target: number, signal: AbortSignal) {
    const page = await this.read(0);
    signal.throwIfAborted();
    // Plain sources and large insertions usually have a one-to-one line mapping.
    if (target <= page.total_rows) {
      const guess = await this.row(target - 1);
      if (guess.number === target && !guess.continuation && guess.kind !== "removed") return target - 1;
    }
    const ranges = await this.index(page, signal);
    const seek = async (old: boolean) => {
      let low = 0,
        high = page.total_rows;
      const omitted = ranges.map((r) => {
        const from = r.start + (old ? r.removed : 0);
        return { from, end: from + (old ? r.added : r.removed) };
      });
      while (low < high) {
        signal.throwIfAborted();
        let mid = Math.floor((low + high) / 2);
        const skipped = omitted.find((item) => mid >= item.from && mid < item.end);
        if (skipped) {
          if (skipped.end >= high) {
            high = skipped.from;
            continue;
          }
          mid = skipped.end;
        }
        const row = await this.row(mid);
        const n = row.number;
        if (n === target && !row.continuation) return mid;
        if (n !== null && n < target) low = mid + 1;
        else high = mid;
      }
    };
    // A deletion may be the only remaining record of a requested line.
    return (await seek(false)) ?? (ranges.some((r) => r.removed) ? await seek(true) : undefined);
  }
}
