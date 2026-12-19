import { memo, useMemo, type ReactNode } from "react";
import { highlightCode, languageForPath } from "../../code-format";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";
import type { DiffRow } from "../../../../../packages/client-core/changes/review-layout";

export interface LineOptions {
  numbers: boolean;
  highlight: boolean;
  spaces: boolean;
  wrap: boolean;
}
export interface Match {
  row: number;
  column: number;
  length: number;
  continuation?: Map<number, Match>;
}
type Range = [number, number];

// Keep the word matcher bounded even for generated single-line files.
function wordEdits(value: string, other: string): Range[] {
  if (value === other || !value) return [];
  const tokens = (s: string) => s.match(/[\p{L}\p{N}_$]+|\s+|./gu) ?? [];
  const left = tokens(value);
  const right = tokens(other);
  if (left.length * right.length > 16000) return [];
  const scores = Array.from({ length: left.length + 1 }, () => new Uint16Array(right.length + 1));
  for (let i = left.length - 1; i >= 0; i--)
    for (let j = right.length - 1; j >= 0; j--)
      scores[i][j] =
        left[i] === right[j] ? scores[i + 1][j + 1] + 1 : Math.max(scores[i + 1][j], scores[i][j + 1]);
  let i = 0,
    j = 0,
    offset = 0;
  const edits: Range[] = [];
  while (i < left.length) {
    if (left[i] === right[j]) {
      offset += left[i++].length;
      j++;
    } else if (j < right.length && scores[i][j + 1] > scores[i + 1][j]) {
      j++;
    } else {
      const end = offset + left[i++].length;
      const last = edits.at(-1);
      if (last?.[1] === offset) last[1] = end;
      else edits.push([offset, end]);
      offset = end;
    }
  }
  return edits;
}

function SourceLine({
  row,
  partner,
  path,
  settings,
  hit,
}: {
  row: DiffRow;
  partner?: DiffRow;
  path: string;
  settings: LineOptions;
  hit?: Match;
}) {
  const content = row.content;
  const syntax = !row.continuation && content.length <= 500 && row.kind !== "context";
  const edits = useMemo(() => {
    if (!syntax || !settings.highlight || !partner || partner.continuation || partner.content.length > 500)
      return [];
    return wordEdits(content, partner.content);
  }, [syntax, settings.highlight, content, partner]);
  const markup = useMemo(() => {
    const language = languageForPath(path);
    const marks = hit ? [[hit.column, hit.column + hit.length] as Range] : edits;
    const pieces: ReactNode[] = [];
    let start = 0;
    function add(end: number, emphasis: boolean) {
      if (end <= start) return;
      const value = content.slice(start, end);
      const displayed = settings.spaces
        ? value.split(/([ \t])/).map((part, i) =>
            part === " " || part === "\t" ? (
              <span className="review-space" key={i} data-symbol={part === " " ? "·" : "→"}>
                {part}
              </span>
            ) : (
              part
            ),
          )
        : value;
      if (emphasis) {
        pieces.push(
          <mark key={start} className={hit ? "review-match" : "review-word"}>
            {displayed}
          </mark>,
        );
      } else if (syntax && marks.length <= 16 && !settings.spaces) {
        pieces.push(
          <span key={start} dangerouslySetInnerHTML={{ __html: highlightCode(value, language) }} />,
        );
      } else pieces.push(<span key={start}>{displayed}</span>);
      start = end;
    }
    for (const [from, to] of marks) {
      add(from, false);
      add(to, true);
    }
    add(content.length, false);
    return pieces;
  }, [content, path, settings.spaces, syntax, hit, edits]);
  return <code className="hljs">{markup}</code>;
}

export const ReviewLine = memo(function ReviewLine({
  row,
  partner,
  index,
  path,
  settings,
  hit,
  side,
  oldDelta,
  ignored,
  empty,
  height,
  active,
  expand,
}: {
  row?: DiffRow;
  partner?: DiffRow;
  index: number;
  path: string;
  settings: LineOptions;
  hit?: Match;
  side: "left" | "right" | "unified" | "source";
  oldDelta: number;
  ignored?: boolean;
  empty: boolean;
  height: number;
  active: boolean;
  expand?: (index: number) => void;
}) {
  const t = useTranslation();
  const kind = empty
    ? "review-blank"
    : !row
      ? "placeholder"
      : ignored || side === "source"
        ? "normal"
        : row.kind;
  const symbol = kind === "removed" ? "−" : kind === "added" ? "+" : "";
  const number = row?.continuation ? "↳" : row?.number;
  const previous = ignored && side === "unified" ? partner?.number : number;
  const old =
    row?.oldNumber ??
    (typeof number === "number" && kind === "normal" && !ignored ? number + oldDelta : previous);
  return (
    <div
      data-index={index}
      style={{ minHeight: height }}
      className={`code-line review-line ${kind}${active ? " current-change" : ""}`}
    >
      {kind === "context" && expand ? (
        <button
          className="review-fold"
          type="button"
          aria-label={t("Expand unchanged lines")}
          data-tooltip={t("Expand unchanged lines")}
          onClick={() => expand(index)}
        >
          <Glyph name="unfold" size={14} />
          {row?.content}
        </button>
      ) : (
        <>
          <span className="review-gutter" aria-hidden="true">
            {settings.numbers && side === "unified" && (
              <span className="line-number">{kind === "added" ? "" : old}</span>
            )}
            {settings.numbers && (
              <span className="line-number">
                {side === "unified" && kind === "removed" ? "" : side === "left" ? old : number}
              </span>
            )}
            {side !== "source" && <span className="line-symbol">{symbol}</span>}
          </span>
          {row ? (
            <SourceLine
              row={row}
              partner={ignored ? undefined : partner}
              path={path}
              settings={settings}
              hit={hit}
            />
          ) : (
            <code />
          )}
          {row?.no_newline && (
            <span className="change-eof" data-tooltip={t("No newline at end of file")}>
              ∎
            </span>
          )}
        </>
      )}
    </div>
  );
});
