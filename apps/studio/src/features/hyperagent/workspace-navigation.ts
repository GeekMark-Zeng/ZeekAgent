import type { ClientContext, ConversationSource } from "../../state/client-context";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";

export function openNoticeWorkspace(client: ClientContext, source: RecordValue) {
  const kind = text(source.kind);
  const workspace = text(source.workspace_id);
  const session = text(source.session_id);
  if (!workspace || !session) return;
  const reference = {
    id: text(source.id),
    version: number(source.version),
    runId: text(source.run_id),
    generation: number(source.generation),
  };
  let destination: ConversationSource | undefined;
  if (kind === "approval" || kind === "question")
    destination = { kind, ...reference };
  else if (kind === "message")
    destination = { kind, ...reference, digest: text(source.digest) };
  client.selectWorkspace(workspace);
  client.selectSession(session, destination);
}
