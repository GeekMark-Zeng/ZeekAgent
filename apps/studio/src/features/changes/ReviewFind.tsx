import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import type { ReviewPages } from "./review-document";
import type { ReviewLayout } from "../../../../../packages/client-core/changes/review-layout";
import type { Match } from "./ReviewLine";
import type { ReviewTool } from "./ReviewToolbar";

async function seek(
  pages: ReviewPages,
  layout: ReviewLayout,
  query: string,
  tool: ReviewTool,
  current: Match | undefined,
  reverse: boolean,
  exact: boolean,
  signal: AbortSignal,
): Promise<Match | undefined> {
  const first = current ? layout.project(current.row) : reverse ? layout.length - 1 : 0;
  if (tool === "line") {
    const row = await pages.findLine(Number(query), signal);
    if (row === undefined) return;
    return { row, column: 0, length: (await pages.row(row)).content.length };
  }
  const needle = exact ? query : query.toLowerCase();
  for (let step = 0; step < layout.length + (current ? 1 : 0); step++) {
    const index = (first + (reverse ? -step : step) + layout.length) % layout.length;
    const line = layout.position(index);
    let candidates = [line.primary];
    if (layout.split && !line.shared && line.before !== undefined && line.after !== undefined) {
      candidates = [line.before, line.after];
      if (reverse) candidates.reverse();
    }
    for (const raw of candidates) {
      signal.throwIfAborted();
      if (!step && current && (reverse ? raw > current.row : raw < current.row)) continue;
      const row = await pages.row(raw);
      if (row.kind === "context") continue;
      let content = exact ? row.content : row.content.toLowerCase();
      const limit = content.length;
      const lengths = [limit];
      // Text pages may split a single source line. Only extend the searchable suffix,
      // never match through the newline separating two source lines.
      while (content.length - limit < needle.length - 1) {
        const index = raw + lengths.length;
        const offset = pages.offset(index);
        if (index >= (pages.get(pages.offset(raw))?.total_rows ?? 0)) break;
        const next = (pages.get(offset) ?? (await pages.read(offset))).rows[index - offset];
        if (!next?.continuation || next.kind !== row.kind || next.number !== row.number) break;
        content += exact ? next.content : next.content.toLowerCase();
        lengths.push(next.content.length);
      }
      const sameRow = !step && current?.row === raw;
      if (sameRow && reverse && current.column === 0) continue;
      const column = reverse
        ? content.lastIndexOf(needle, sameRow ? current.column - 1 : limit - 1)
        : content.indexOf(needle, sameRow ? current.column + current.length : 0);
      if (column < 0 || column >= limit) continue;
      const match: Match = { row: raw, column, length: Math.min(query.length, limit - column) };
      let remaining = query.length - match.length;
      for (let i = 1; i < lengths.length && remaining > 0; i++) {
        const length = Math.min(lengths[i], remaining);
        match.continuation ??= new Map();
        match.continuation.set(raw + i, { row: raw + i, column: 0, length });
        remaining -= length;
      }
      return match;
    }
  }
}

export function ReviewFind({
  tool,
  pages,
  layout,
  ready,
  hit,
  reveal,
  close,
  reportError,
}: {
  tool: ReviewTool;
  pages: ReviewPages;
  layout: ReviewLayout;
  ready: boolean;
  hit?: Match;
  reveal: (result?: Match) => void;
  close: () => void;
  reportError: (message: string) => void;
}) {
  const t = useTranslation();
  const [value, setValue] = useState("");
  const [exact, setExact] = useState(false);
  const [state, setState] = useState<"idle" | "searching" | "missing">("idle");
  const [submitted, setSubmitted] = useState<boolean>();
  const pending = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const line = tool === "line";
  const label = t(line ? "Go to line" : "Find in file");
  useEffect(() => {
    input.current?.focus();
    setState("idle");
    return () => pending.current?.abort();
  }, [pages, layout, tool]);
  function reset() {
    pending.current?.abort();
    setSubmitted(undefined);
    setState("idle");
    reveal();
  }
  const invalid = line ? !/^[1-9]\d*$/.test(value) : !value;
  const disabled = !ready || invalid;
  useEffect(() => {
    if (!ready || submitted === undefined) return;
    setSubmitted(undefined);
    void find(submitted);
  }, [ready, submitted]);
  async function find(reverse = false) {
    if (invalid) return;
    if (!ready) {
      // Switching out of folded context may still be fetching the first full page.
      setSubmitted(reverse);
      return;
    }
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setState("searching");
    try {
      const result = await seek(
        pages,
        layout,
        value,
        tool,
        line ? undefined : hit,
        reverse,
        exact,
        controller.signal,
      );
      if (!controller.signal.aborted) {
        reveal(result);
        setState(result ? "idle" : "missing");
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setState("idle");
        reportError(error instanceof Error ? error.message : String(error));
      }
    }
  }
  return (
    <div className="review-find" role="search">
      <Glyph name={line ? "number" : "search"} size={14} />
      <input
        ref={input}
        type="search"
        inputMode={line ? "numeric" : "text"}
        value={value}
        placeholder={label}
        aria-label={label}
        onChange={(event) => {
          reset();
          setValue(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void find(event.shiftKey);
          }
        }}
      />
      {state !== "idle" && (
        <small role="status">{t(state === "searching" ? "Searching…" : "No matches")}</small>
      )}
      {!line && (
        <>
          <IconButton
            icon="typography"
            label="Match case"
            aria-pressed={exact}
            onClick={() => {
              reset();
              setExact(!exact);
            }}
          />
          <IconButton icon="up" label="Previous match" disabled={disabled} onClick={() => void find(true)} />
        </>
      )}
      <IconButton
        icon={line ? "right" : "down"}
        label={line ? "Go to line" : "Next match"}
        disabled={disabled}
        onClick={() => void find()}
      />
      <IconButton icon="close" label="Close search" onClick={close} />
    </div>
  );
}
