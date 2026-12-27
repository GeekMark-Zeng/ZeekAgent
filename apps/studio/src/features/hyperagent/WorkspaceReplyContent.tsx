import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { useQuery } from "../../state/queries";
import { ArtifactPreview } from "../conversation/ArtifactPreview";
import { conversationBlocks } from "../../../../../packages/client-core/conversation/conversation-activity";
import { briefWorkspaceReport, workspacePreview } from "./WorkspaceSummary";

const artifactImage = /!\[[^\]\r\n]*\]\(\/api\/v1\/artifacts\/([a-zA-Z0-9_-]+)\/content(?:\s+"[^"\r\n]*")?\)/g;

export function workspaceReplyProse(value: unknown) {
  const paragraphs = text(value).replace(artifactImage, "").trim().split(/\n\s*\n/);
  return paragraphs.filter(paragraph => {
    const start = paragraph.trimStart();
    if (/^\[[^\]\r\n]+\]\(/.test(start)) return true;
    return start.length > 0 && !/^(?:```(?:json)?\s*[{[]|[\[{]|(?:source assignment|criterion id)\s*:)/i.test(start);
  }).join("\n\n");
}

export function WorkspaceReplyContent({ source, fallback, brief = false, textOnly = false }: {
  source: RecordValue;
  fallback?: string;
  brief?: boolean;
  textOnly?: boolean;
}) {
  const t = useTranslation();
  const id = text(source.id);
  const session = text(source.session_id);
  const digest = text(source.digest);
  const version = number(source.version);
  const pinned = source.kind === "message" && !!(id && session && digest && version);
  const response = useQuery("getMessage", { path: { message_id: id } }, pinned);
  const message = response.row;
  const current = pinned && !response.error && message.status === "completed" && message.role === "assistant" &&
    message.id === id && message.session_id === session && message.version === version &&
    message.content_digest === digest;
  const blocks = current ? conversationBlocks(message) : [];
  const answer = blocks.filter(block => block.type === "text").map(block => text(block.text)).join("\n\n");
  const prose = brief ? workspaceReplyProse(answer) ||
    workspacePreview(workspaceReplyProse(fallback), source.label ?? source.excerpt) :
    answer.replace(artifactImage, "").trim() || fallback;
  if (textOnly) return prose ? <MarkdownMessage text={brief ? briefWorkspaceReport(prose) : prose} /> : null;
  const visuals = new Set(blocks.filter(block => block.type === "image" || block.type === "artifact")
    .map(block => text(record(block).artifact_id)).filter(Boolean));
  for (const match of answer.matchAll(artifactImage)) visuals.add(match[1]);
  if (!prose && !visuals.size && !brief && pinned) {
    return <p>{t(response.loaded || response.error ? "Source unavailable" : "Loading…")}</p>;
  }
  return <>
    {prose && <MarkdownMessage text={brief ? briefWorkspaceReport(prose) : prose} />}
    {[...visuals].map(artifact => <ArtifactPreview key={artifact} id={artifact} image inlineSession={session} />)}
  </>;
}
