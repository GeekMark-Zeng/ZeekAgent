import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { openNoticeWorkspace } from "./workspace-navigation";

const summaryLimit = 220;
const processReference = /[ \t]*[(\uff08](?:(?:process|\u8fdb\u7a0b)\s+)?\x60?process_[a-f0-9]{32}\x60?[)\uff09]/giu;
const processHandle = String.raw`\x60?process_[a-f0-9]{32}\b\x60?`;
const testRecord = new RegExp(
  String.raw`(?:\u5b8c\u6574)?(?:\u547d\u540d)?\u6d4b\u8bd5\u8bb0\u5f55[ \t]*${processHandle}` +
  String.raw`[ \t]*[:\uff1a][ \t]*(\d+)\s*\u9879(\u901a\u8fc7|\u5931\u8d25)`, "gu",
);
const attachedHandle = new RegExp(
  String.raw`[ \t]*${processHandle}[ \t]*(?=[\uff08\uff09\uff0c\uff1a\u3002\uff1b])`, "gu",
);
const assertionCode = String.raw`\x60?E[a-f0-9]{12}\b\x60?`;
const assertionList = String.raw`${assertionCode}(?:[ \t]*[,\u3001\uff0c][ \t]*${assertionCode})*`;
const assertionLabel = String.raw`(?:\u65ad\u8a00(?:\u5206\u522b\u4e3a|\u4e3a)?|assertions?(?: IDs?)?)`;
const assertionRefs = String.raw`${assertionLabel}[ \t]*[:\uff1a]?[ \t]*${assertionList}`;
const parentheticalAssertions = new RegExp(
  String.raw`[ \t]*[(\uff08][ \t]*${assertionRefs}[ \t]*[)\uff09]`, "giu",
);
const finalAssertions = new RegExp(
  String.raw`[,\uff0c][ \t]*${assertionRefs}(?=[ \t]*(?:[.;!?\u3002\uff1b\uff01\uff1f\n]|$))`, "giu",
);
const receiptOutcome = new RegExp(
  String.raw`\uff1b[ \t]*${processHandle}[ \t]+(\u901a\u8fc7|\u5931\u8d25)(?=\u3002)`, "gu",
);
const trailingProcess = new RegExp(
  "[:\\uff1a][ \\t]*" + processHandle + "(?=[ \\t]*(?:[.;!?\\u3002\\uff1b\\uff01\\uff1f\\n]|$))", "giu",
);
const benchmarkReceipt = new RegExp(
  "(\\u57fa\\u51c6)(?:\\u56de\\u6267|\\u6536\\u636e)[ \\t]*" + processHandle + "[ \\t]*(?=[:\\uff1a])", "giu",
);
const processLabel = new RegExp(
  String.raw`\bprocess_id(?:[ \t]*[:=\uff1a][ \t]*|[ \t]+)${processHandle}`, "giu",
);
const terminalLabel = new RegExp(
  String.raw`[,\uff0c][ \t]*${processLabel.source}(?=[ \t]*(?:[\uff1a\uff1b\u3002:;.!?\n]|$))`, "giu",
);
const executorClause = new RegExp(
  String.raw`(\u8fd0\u884c)[ \t]*\u7531[ \t]*${processHandle}[ \t]*\u6267\u884c(?=\s*[,\uff0c\u3002])`, "gu",
);
const commandContext = /[(\uff08]\s*(?:cwd\s*=\s*[^;\uff1b()\uff08\uff09\n]+[;\uff1b]\s*)?process_id(?:\s*[:=\uff1a]\s*|[ \t]+)\x60?process_[a-f0-9]{32}\x60?\s*[)\uff09]/giu;
const trailingReceipt = /[,\uff0c]\s*\x60?process_[a-f0-9]{32}\x60?(?=\s*[)\uff09])/giu;
const processTail = new RegExp(
  "[,\\uff0c]\\s*(?:(?:final |verification )?(?:process|receipt)|" +
  "(?:\u6700\u7ec8)?(?:\u9a8c\u8bc1)?(?:\u8fdb\u7a0b|\u6536\u636e|\u56de\u6267))" +
  "\\s*[:\\uff1a]?\\s*\\x60?process_[a-f0-9]{32}\\x60?(?=\\s*[\\uff1b\\u3002;.!?\\n]|$)", "giu",
);
const entry = /\b(?:entry(?:point)?|run|usage)\b|\u5165\u53e3|\u8fd0\u884c\u65b9\u5f0f/iu;
const blocker =
  /\b(blocked|incomplete|unverified|unresolved|unable|failed|warning|cannot (?:prove|confirm))\b|\u53d7\u963b|\u963b\u585e|\u672a\u901a\u8fc7|\u4ecd\u7f3a|\u5931\u8d25(?=[\u3002\uff0c\uff1a\uff1b]|$)|\u672a\u9a8c\u8bc1|(?:[\u4e0d\u672a]\u80fd?|\u65e0\u6cd5)\u8bc1\u660e/iu;
const limitation =
  /\blimitations?\b|\u7f3a\u53e3|\u9650\u5236|\u5efa\u8bae|(?:\u5c1a\u65e0|\u672a\u53d6\u5f97).{0,8}\u590d\u6838/iu;
const result = /\b(tests?|passed|failed|measured|unittest)\b|\/s\b|\u901a\u8fc7|\u7528\u4f8b|\u5b9e\u6d4b|\/\u79d2/iu;

// Only shorten positive test-run boilerplate with an explicit result. Keep commands
// that describe an entry point or a failure; those are needed to act on the finding.
const runner = "(?:python[\\d.]* -m (?:unittest|pytest)|pytest|node --test|npm test)";
const passedSuite = new RegExp(
  "(?:^|(?<=[\\n\\u3002\\uff1b]))[ \\t]*(?:\u6700\u7ec8\\s*)?\\x60" + runner +
  "\\b[^\\x60\\r\\n]{0,180}\\x60\\s*(\\d+)\\s*\u9879(?:\u6d4b\u8bd5)?\u5168\u90e8?\u901a\u8fc7" +
  "(?=[\\uff08(\\uff0c\\uff1b\\u3002]|$)", "gu",
);
const suiteResult = new RegExp(
  "\\u6574\\u5957\\s*\\x60" + runner + "[ \\w./-]{0,150}\\x60\\s*" +
  "\\u5728\\s*\\x60?process_[a-f0-9]{32}\\x60?\\s*\\u4e2d\\s*(\\d+)\\s*\\u9879\\u901a\\u8fc7", "gu",
);
const targetedResult =
  /\u805a\u7126\u7528\u4f8b\s+\x60?process_[a-f0-9]{32}\x60?\s*\u7684\s*(\d+)\s*\u9879\u901a\u8fc7/gu;
const inReceipt = /\u5728\s*\x60?process_[a-f0-9]{32}\x60?\s*\u4e2d\s*/gu;
const successfulRun = new RegExp(
  "(?:\u6700\u7ec8\\s*)?(?:verbose\\s+)?(?:unittest|pytest)\\s*\u8fdb\u7a0b\\s*" +
  "\\x60?process_[a-f0-9]{32}\\x60?\\s*\u5168\u90e8\\s*(\\d+)\\s*\u9879\u901a\u8fc7", "giu",
);
const receiptRun = new RegExp(
  "(?:\u6536\u636e|\u56de\u6267|\u8fdb\u7a0b)\\s*\\x60?process_[a-f0-9]{32}\\x60?\\s*" +
  "(?:\u6267\u884c)?\u5168\u90e8\\s*(\\d+)\\s*\u9879\\s*(?:verbose\\s+)?(?:unittest|pytest)\\s*" +
  "(?:\u5747|\u5168\u90e8)?\u901a\u8fc7", "giu",
);
const testResult = new RegExp(
  "^(?:\u5b8c\u6574)?(?:\u6d4b\u8bd5\u547d\u4ee4|(?:\u5b9e\u9645)?\u8fd0\u884c)\\s*\\x60?" + runner +
  "[ \\w./-]{0,150}\\x60?\\s*(?:[\u540e\uff0c]\\s*)?" +
  "(\u901a\u8fc7\\s*\\d+/\\d+|\\d+\\s*\u9879(?:\u6d4b\u8bd5)?(?:\u5168\u90e8)?\u901a\u8fc7)(?=[\uff0c\uff1b\u3002]|$)", "u",
);
const testLocation = /\u5728\s*\x60?[\w./-]+\x60?\s*\u65b0\u589e\s+\x60?test_[\w.]+\x60?\s*[:\uff1a]/u;

const measurementScope =
  /(?:\u5355\u8fdb\u7a0b|single[- ]process|exclud(?:es?|ing)|\u4e0d(?:\u5305)?\u542b).*(?:CLI|\u5e76\u53d1|concurren)/iu;
const recheckScope = /\b(?:not (?:rerun|rechecked)|did not (?:rerun|repeat))\b|\u672a(?:\u91cd\u8dd1|\u590d\u6d4b|\u91cd\u590d\u6267\u884c)/iu;
const targetedRun = new RegExp(
  "((?:\u5b9a\u5411|\u4e13\u9879)(?:\u5b9e\u9645)?(?:\u6267\u884c|\u91cd\u8dd1|\u590d\u6d4b))" +
  "[:\uff1a]?\\s*\\x60" + runner + "\\b[^\\x60\\n]{0,256}\\x60(?=[\uff0c,]\\s*\\d+\\s*\u9879\u901a\u8fc7)", "u",
);

// Keep an entry heading and its first non-test command together even when the heading
// already contains a code span for the working directory.
function readableEntries(parts: string[]) {
  const joined = new Set<number>();
  const rows = parts.map((part, i) => {
    if (!entry.test(part) || !/[:\uff1a]$/u.test(part)) return part;
    const failed = blocker.test(part);
    for (let j = i + 1; j < Math.min(i + 5, parts.length); j++) {
      const line = parts[j];
      if (!/^(?:[^\x60]{0,30}[:\uff1a]\s*)?\x60[^\x60\n]+\x60[.\u3002]?$/u.test(line)) break;
      if (failed || !/^(?:tests?\b|\u6d4b\u8bd5)|\b(?:unittest|pytest|npm test|node --test)\b/iu.test(line)) {
        joined.add(j);
        return part + (part.endsWith(":") ? " " : "") + line;
      }
    }
    return failed || limitation.test(part) ? part : "";
  });
  return rows.filter((line, i) => line && !joined.has(i));
}

function focusOnResult(part: string) {
  if (blocker.test(part)) return part;
  return part.replace(targetedRun, "$1").replace(testResult, (_, outcome: string) => /^\d/u.test(outcome)
      ? outcome.replace(/\u9879(?!\u6d4b\u8bd5)/u, "\u9879\u6d4b\u8bd5") : "\u6d4b\u8bd5" + outcome)
    .replace(/(\d\s*\u6b21[^\s\uff0c\u3002]{1,16})\u6d4b\u8bd5\u5b9e\u6d4b(?=\s*\d)/u, "$1\u7528\u65f6")
    .replace(testLocation, "\u8865\u5145\u4e86\u6d4b\u8bd5\uff0c")
    .replace(/\uff0c(?:\u540c\u4e00)?\u8fdb\u7a0b\u8f93\u51fa\u4e86(?:\u57fa\u51c6)?\u65ad\u8a00(?=\u3002)/u, "");
}

// Preserve standalone sentences when condensing a structured workspace report.
function sentenceText(part: string) {
  const sentence = part.replace(
    /^(?:tests?|verification|\u9a8c\u8bc1|\u6d4b\u8bd5|\u6027\u80fd\u5b9e\u6d4b)[:\uff1a]\s*(?=.{0,32}(?:tests?\b|\u6d4b\u8bd5|\u901a\u8fc7|\u7528\u65f6))/iu,
    "",
  );
  if (/[\u3002\uff01\uff1f.!?]$/u.test(sentence)) return sentence;
  if (/[\u3400-\u9fff]/u.test(sentence)) return sentence.replace(/\uff1b$/u, "") + "\u3002";
  return sentence.replace(/;$/, "") + ".";
}

// A command or a test name can contain sentence punctuation. Skip whole inline
// spans while retaining the original offsets and the separators between clauses.
function reportSentences(value: string) {
  const boundaries = /\x60[^\x60\n]+\x60|[\u3002\uff01\uff1f\uff1b]|[.!?;](?=\s)|\n+|\uff0c(?=\u8986\u76d6)|\u3001(?=.{0,6}\x60)/gu;
  const parts = [];
  let start = 0;
  for (const { 0: token, index } of value.matchAll(boundaries)) {
    if (token.startsWith("\x60")) continue;
    if (token === ";" || token === "\uff1b") {
      // A short caveat often qualifies the preceding measurement or continues a list of limits.
      const lead = value.slice(start, index).replace(/\x60[^\x60\n]+\x60/gu, "");
      const tail = value.slice(index + 1, index + 111).split(/[\n\u3002\uff01\uff1f]|[.!?](?=\s|$)/u, 1)[0];
      if (index - start + tail.length < summaryLimit / 2 && (limitation.test(lead) ||
        (/\d/u.test(lead) && result.test(lead) &&
          /\b(?:only|excludes?|excluding|without)\b|\u4e0d(?:\u542b|\u5305\u542b|\u8ba1)|\u4ec5/iu.test(tail)))) continue;
    }
    const next = index + token.length;
    parts.push(value.slice(start, /[\n\uff0c\u3001]/u.test(token) ? index : next));
    start = next;
  }
  parts.push(value.slice(start));
  return parts;
}

// Prefer ordered excerpts with measured outcomes and limitations over command metadata.
export function briefWorkspaceReport(value: string) {
  // Remove a complete receipt before splitting on punctuation inside its metadata.
  const cleaned = value.slice(0, 4096)
    .replace(parentheticalAssertions, "").replace(finalAssertions, "")
    .replace(testRecord, "$1 \u9879\u6d4b\u8bd5$2")
    .replace(receiptOutcome, "\uff0c\u6d4b\u8bd5$1")
    .replace(receiptRun, "$1 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7")
    .replace(/\u65b0\u589e\u547d\u540d\u6d4b\u8bd5\s*\x60test_[\w.]+\x60\uff0c([^\u3002\n]+)/gu,
      (phrase, detail: string) => blocker.test(detail) || /^(?:\u4f46|\u5374|\u4ecd|\u672a)/u.test(detail)
        ? phrase : detail)
    .replace(passedSuite, "$1 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7")
    .replace(successfulRun, "$1 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7")
    .replace(suiteResult, "\u5b8c\u6574\u56de\u5f52\u4e2d\uff0c$1 \u9879\u6d4b\u8bd5\u901a\u8fc7")
    .replace(targetedResult, " $1 \u9879\u4e13\u9879\u6d4b\u8bd5\u901a\u8fc7")
    .replace(inReceipt, "").replace(commandContext, "").replace(executorClause, "$1")
    .replace(terminalLabel, "").replace(processLabel, "")
    .replace(benchmarkReceipt, "$1").replace(trailingProcess, "")
    .replace(/\uff08\u540c\u4e00\u6d4b\u8bd5\u8f93\u51fa\uff09/gu, "")
    .replace(trailingReceipt, "").replace(processReference, "")
    .replace(processTail, "").replace(attachedHandle, "")
    .replace(/\x60?\bprocess_[a-f0-9]{32}\b\x60?/giu, "").trim();
  if (cleaned.length <= summaryLimit) return cleaned;
  const sentences = readableEntries(reportSentences(cleaned
    .replace(/^[ \t]*[-*+]\s+/gmu, "")
    .replace(/\*\*([^*\n]+)\*\*/gu, "$1"))
    .map(part => focusOnResult(part.trim())).filter(Boolean));
  // "failed" in a passing test's name does not describe the status of the task.
  const prose = sentences.map(part => part.replace(/\x60[^\x60\n]+\x60/gu, " "));
  const keep = new Set<number>();
  const entryIndex = prose.findIndex((part, i) => entry.test(part) && sentences[i].includes("\x60"));
  let remaining = summaryLimit;
  function include(index: number) {
    let sentence = sentences[index];
    if (!sentence || keep.has(index) || [...keep].some(i => sentences[i] === sentence)) return;
    // Measure the rendered sentence, including at most one paragraph separator.
    const width = (part: string) => sentenceText(part).length + (keep.size ? 2 : 0);
    if (width(sentence) > remaining) {
      // Drop a trailing example as a whole, never the measured outcome or any caveat.
      const withoutExample = sentence.replace(
        /((?:passed|\u901a\u8fc7)\s*\d+\/\d+)[,\uff0c]\s*(?:including|\u5305\u542b(?:\u547d\u540d)?\u6d4b\u8bd5)\s*\x60[^\x60\n]+\x60[.;\uff1b\u3002]?$/iu,
        "$1",
      );
      if (width(withoutExample) > remaining) return;
      sentence = sentences[index] = withoutExample;
    }
    keep.add(index);
    remaining -= width(sentence);
  }
  include(prose.findIndex(part => blocker.test(part)));
  include(prose.findIndex(part => recheckScope.test(part)));
  const opening = sentences[0] ?? "";
  if (opening.length > summaryLimit / 2 && /^(?:\u4fee\u590d\u4e86|\u5df2\u4fee\u590d)/u.test(opening) &&
    !blocker.test(opening) && !limitation.test(opening)) {
    const detail = opening.slice(opening.indexOf("\uff1a") + 1);
    if (detail.length < opening.length && detail.length <= summaryLimit / 2) sentences[0] = detail;
  }
  if (/^(?:fixed\b|(?:\u53d1\u73b0\u5e76|\u5df2)?\u4fee\u590d)/iu.test(opening)) include(0);
  if (entryIndex >= 0) {
    const line = sentences[entryIndex];
    const firstPath = line.match(/^([^\x60]{0,60})(\x60[^\x60\n]+\x60)/u);
    if (firstPath && line.length > 60 && !result.test(line) && !blocker.test(line) && !limitation.test(line)) {
      const [, prefix, command] = firstPath;
      if (prefix.endsWith("\uff1a") && /^\s*\u4e3a\s*(?:CLI\s*)?\u5165\u53e3/iu.test(line.slice(firstPath[0].length))) {
        sentences[entryIndex] = prefix.slice(0, -1) + "\u3002\u8fd0\u884c\u5165\u53e3\u4e3a " + command;
      } else if (entry.test(prefix) && !line.slice(firstPath[0].length).includes("`")) {
        sentences[entryIndex] = firstPath[0];
      }
    }
  }
  for (let index = sentences.length - 1; index >= 0; index--) {
    if (limitation.test(prose[index])) {
      include(index);
      break;
    }
  }
  // Reserve one short, explicitly labelled launch line alongside the summary.
  // A version number in a directory name must not compete with a measured result.
  const launch = sentences[entryIndex];
  if (launch && launch.length <= 78 && !/\b(?:unittest|pytest|npm test|node --test)\b/iu.test(launch)) {
    remaining += 80;
    include(entryIndex);
  }
  sentences.forEach((part, index) => {
    if (/\d/.test(part) && /\/s\b|\/\u79d2|\u5b9e\u6d4b|\bmeasured\b/iu.test(part)) {
      include(index);
      const scope = prose[index + 1] ?? "";
      if (keep.has(index) && scope.length <= 60 && measurementScope.test(scope)) {
        include(index + 1);
      }
    }
  });
  // A partial example command must not crowd the actual test results out of the summary.
  sentences.forEach((part, index) => {
    if (index !== entryIndex && /\d/.test(prose[index]) && result.test(part)) include(index);
  });
  include(entryIndex);
  include(0);
  if (!keep.size || (keep.size === 1 && keep.has(0))) return briefWorkspaceSummary(cleaned);
  const selected = [...keep].sort((a, b) => a - b);
  return selected.map((index, i) => {
    const separate = index === entryIndex || limitation.test(sentences[index]) ||
      blocker.test(sentences[index]) || selected[i - 1] === entryIndex;
    return (i === 0 ? "" : separate ? "\n\n" : " ") + sentenceText(sentences[index]);
  }).join("");
}

// Earlier notices carried at most 160 scalar values, current ones carry 180.
// Only apply that convention to the preview, never to a fetched original.
export function workspacePreview(body: string, raw: unknown) {
  if (!body || /[.!?\u3002\uff01\uff1f\u2026]$/u.test(body)) return body;
  const label = text(raw);
  if (label.length < 160 || label.length > 360 || ![160, 180].includes(Array.from(label).length)) return body;
  const marked = body.trimEnd() + "\u2026";
  const finished = briefWorkspaceSummary(marked);
  const omitted = body.slice(finished.length);
  // A clipped caution must not turn a mixed result into a success message.
  return blocker.test(omitted) || limitation.test(omitted) ? marked : finished;
}

export function briefWorkspaceSummary(value: unknown, limit = summaryLimit) {
  const summary = text(value).trim();
  const characters = Array.from(summary.slice(0, limit * 2));
  if (characters.length <= limit && !summary.endsWith("\u2026")) return summary;
  const excerpt = characters.slice(0, limit - 1).join("");
  const boundary = [...excerpt.matchAll(/[\u3002\uff01\uff1f]|[.!?](?=\s|\u2026|$)/gu)].at(-1);
  if (boundary && boundary.index >= 10) return excerpt.slice(0, boundary.index + 1);
  const partial = excerpt.replace(/\u2026$/, "").trimEnd();
  const opening = partial.lastIndexOf("`");
  if (opening >= 0 && partial.split("`").length % 2 === 0) {
    return partial.slice(0, opening) + partial.slice(opening + 1) + "\u2026";
  }
  return partial + "\u2026";
}

export function WorkspaceSessionLinks({ sources }: { sources: RecordValue[] }) {
  const t = useTranslation();
  const client = useClient();
  const sessions = new Map<string, RecordValue>();
  for (const source of sources) {
    const id = text(source.session_id);
    if (id && source.workspace_id && !sessions.has(id)) sessions.set(id, source);
  }
  if (!sessions.size) return null;
  return (
    <ul className="hyper-workspace-links" aria-label={t("Workspace conversations")}>
      {[...sessions].map(([id, source]) => {
        const name = text(source.workspace_name);
        const action = t("Open workspace conversation");
        return (
          <li key={id}>
            <button type="button" className="text-button hyper-reply-link" onClick={() => openNoticeWorkspace(client, source)}
              aria-label={name ? `${action} · ${name}` : action}>
              <Glyph name="chat" size={14} />
              {name ? <span data-no-i18n>{name}</span> : action}
              <Glyph name="right" size={12} />
            </button>
          </li>
        );
      })}
    </ul>
  );
}
