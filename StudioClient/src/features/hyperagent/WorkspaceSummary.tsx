import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { openNoticeWorkspace } from "./workspace-navigation";

const summaryLimit = 220;
const processReference = /[ \t]*[(\uff08](?:(?:process|\u8fdb\u7a0b)\s+)?\x60?process_[a-f0-9]{32}\x60?[)\uff09]/giu;
const trailingReceipt = /[,\uff0c]\s*\x60?process_[a-f0-9]{32}\x60?(?=\s*[)\uff09])/giu;
const measuredCommand = /[ \t]*\x60(?:python3?|node|npm|pytest)\s+[^\x60\n]+\x60(?=\s*(?:\u901a\u8fc7|\u4ee5\u79cd))/gu;
const blocker = /\b(blocked|incomplete|unverified|unresolved|unable)\b|\u53d7\u963b|\u672a\u901a\u8fc7|\u4ecd\u7f3a/iu;
const limitation = /\blimitations?\b|\u7f3a\u53e3|\u9650\u5236|\u5efa\u8bae/iu;
const result = /\b(tests?|passed|failed|measured|unittest)\b|\/s\b|\u901a\u8fc7|\u7528\u4f8b|\u5b9e\u6d4b|\/\u79d2/iu;

// Prefer ordered excerpts with measured outcomes and limitations over command metadata.
export function briefWorkspaceReport(value: string) {
  const cleaned = value.slice(0, 4096).replace(trailingReceipt, "").replace(processReference, "").trim();
  if (cleaned.length <= summaryLimit) return cleaned;
  const sentences = cleaned
    .replace(measuredCommand, "")
    .split(/(?<=[\u3002\uff01\uff1f\uff1b])|(?<=[.!?;])\s+|\n+|\uff0c(?=\u8986\u76d6)|\u3001(?=.{0,6}\x60)/u)
    .map(part => part.trim()).filter(Boolean);
  const keep = new Set<number>();
  let remaining = summaryLimit;
  function include(index: number) {
    const sentence = sentences[index];
    if (!sentence || keep.has(index) || sentence.length + 3 > remaining) return;
    keep.add(index);
    remaining -= sentence.length + 3;
  }
  include(sentences.findIndex(part => blocker.test(part)));
  include(0);
  for (let index = sentences.length - 1; index >= 0; index--) {
    if (limitation.test(sentences[index])) {
      include(index);
      break;
    }
  }
  sentences.forEach((part, index) => {
    if (/\d/.test(part) && result.test(part)) include(index);
  });
  if (!keep.size || (keep.size === 1 && keep.has(0))) return briefWorkspaceSummary(cleaned);
  const selected = [...keep].sort((a, b) => a - b);
  return selected.map((index, i) => {
    const gap = i === 0 ? "" : selected[i - 1] + 1 === index ? " " : " \u2026 ";
    return gap + sentences[index];
  }).join("");
}

export function briefWorkspaceSummary(value: unknown) {
  const summary = text(value).trim();
  const limit = summaryLimit;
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
