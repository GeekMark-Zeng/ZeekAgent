import { request } from "../../bridge/channel-client";
import { record, records, text, type RecordValue } from "../../state/records";
import { conversationBlocks } from "../conversation/conversation-activity";
import { evidenceReply, peerEvidence } from "./workspace-evidence";

interface ReplySource {
  id: string;
  version: number;
  digest: string;
  task: string;
  run: string;
  generation: number;
  session: string;
  workspaceId: string;
  workspace: string;
}

interface WorkspaceAnswer {
  source: ReplySource;
  requirements: number[];
  body: string;
}

function replySources(row: RecordValue, published: boolean): ReplySource[] {
  if (row.state !== "local_verified" && row.state !== "joint_verified") return [];
  let primary = record(row.reply);
  if (!published) {
    const owner = records(row.participants).find(person => person.task_id === row.owner_task_id);
    const evidence = record(row.evidence);
    if (!owner || !evidence.task_id || evidence.task_id !== row.owner_task_id) return [];
    primary = evidenceReply(evidence, owner);
  }
  const replies = [primary, ...peerEvidence(row).map(proof => evidenceReply(proof))];
  return replies.flatMap(reply => {
    if (reply.kind !== "delivery" || !reply.task_id || !reply.workspace_id || (published && !reply.session_id)
        || !reply.id || typeof reply.version !== "number" || !reply.digest || !reply.run_id
        || typeof reply.generation !== "number") return [];
    return [{ id: text(reply.id), version: reply.version, digest: text(reply.digest), task: text(reply.task_id),
      run: text(reply.run_id), generation: reply.generation, session: text(reply.session_id),
      workspaceId: text(reply.workspace_id), workspace: text(reply.workspace_name) }];
  });
}

async function readAnswer(goal: string, source: ReplySource, signal: AbortSignal): Promise<string> {
  let session = source.session;
  try {
    if (!session) {
      const response = await request("getHyperTask", {
        path: { task_id: source.task }, query: { objective_id: goal }, signal,
      });
      const task = record(response.data);
      if (task.id !== source.task || task.objective_id !== goal || task.run_id !== source.run ||
          task.workspace_id !== source.workspaceId || record(task.execution).generation !== source.generation) return "";
      session = text(task.session_id);
    }
    if (!session) return "";
    const response = await request("getMessage", { path: { message_id: source.id }, signal });
    const message = record(response.data);
    if (message.id !== source.id || message.session_id !== session || message.version !== source.version ||
        message.content_digest !== source.digest || message.role !== "assistant" || message.status !== "completed")
      return "";
    return conversationBlocks(message).filter(block => block.type === "text").map(block => text(block.text))
      .join("\n\n").trim();
  } catch (error) {
    if (record(error).code === "resource_not_found") return "";
    throw error;
  }
}

export async function readWorkspaceAnswers(goal: string, rows: RecordValue[], published: boolean, signal: AbortSignal) {
  const unique = new Map<string, WorkspaceAnswer>();
  rows.forEach((row, index) => {
    for (const source of replySources(row, published)) {
      // The formal section already contains the snapshot-bound observations for this author.
      if (published && row.source_citations_verified === true && text(row.verification_summary)
          && source.id === record(row.reply).id) continue;
      // A workspace rename changes the label, never the frozen identity of its reply.
      const key = JSON.stringify([source.workspaceId, source.session, source.task, source.run, source.generation,
        source.id, source.version, source.digest]);
      const existing = unique.get(key);
      if (existing) existing.requirements.push(index + 1);
      else unique.set(key, { source, requirements: [index + 1], body: "" });
    }
  });
  const answers = [...unique.values()];
  for (let i = 0; i < answers.length; i += 4) {
    signal.throwIfAborted();
    await Promise.all(answers.slice(i, i + 4).map(async answer => {
      answer.body = await readAnswer(goal, answer.source, signal);
    }));
  }
  return answers;
}
