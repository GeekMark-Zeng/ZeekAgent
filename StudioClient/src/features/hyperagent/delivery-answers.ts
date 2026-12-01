import { request } from "../../bridge/channel-client";
import { record, records, text, type RecordValue } from "../../state/records";
import { conversationBlocks } from "../conversation/conversation-activity";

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

function replySource(row: RecordValue, published: boolean): ReplySource | undefined {
  if (row.state !== "local_verified" && row.state !== "joint_verified") return;
  const reply = record(published ? row.reply : row.evidence);
  const owner = published ? reply : records(row.participants).find(p => p.task_id === row.owner_task_id);
  if (!owner || !owner.workspace_id || !reply.task_id || (published
    ? reply.kind !== "delivery" || !reply.session_id
    : reply.task_id !== row.owner_task_id)) return;
  const id = text(published ? reply.id : reply.message_id);
  const version = published ? reply.version : reply.message_version;
  const digest = text(published ? reply.digest : reply.message_digest);
  if (!id || typeof version !== "number" || !digest || !reply.run_id || typeof reply.generation !== "number") return;
  return { id, version, digest, task: text(reply.task_id), run: text(reply.run_id), generation: reply.generation,
    session: published ? text(reply.session_id) : "", workspaceId: text(owner.workspace_id),
    workspace: text(owner.workspace_name) };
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
    const source = replySource(row, published);
    if (!source) return;
    const key = JSON.stringify(source);
    const existing = unique.get(key);
    if (existing) existing.requirements.push(index + 1);
    else unique.set(key, { source, requirements: [index + 1], body: "" });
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
