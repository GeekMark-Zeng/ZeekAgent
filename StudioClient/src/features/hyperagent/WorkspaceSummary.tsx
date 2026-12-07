import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { openNoticeWorkspace } from "./workspace-navigation";

export function briefWorkspaceSummary(value: unknown) {
  const summary = text(value).trim();
  const limit = 220;
  const characters = Array.from(summary);
  if (characters.length <= limit) return summary;
  const excerpt = characters.slice(0, limit - 1).join("");
  const boundary = [...excerpt.matchAll(/[。！？]|[.!?](?=\s)/gu)].at(-1);
  if (boundary && boundary.index >= 10) return excerpt.slice(0, boundary.index + 1) + "…";
  return excerpt.trimEnd() + "…";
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
