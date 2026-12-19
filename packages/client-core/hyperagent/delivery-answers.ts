import type { Request } from "../../client-sdk/transport";
import { number, record, records, text, type RecordValue } from "../records";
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

async function readAnswer(request: Request, goal: string, source: ReplySource, signal: AbortSignal): Promise<string> {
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

export async function readWorkspaceAnswers(request: Request, goal: string, rows: RecordValue[], published: boolean, signal: AbortSignal) {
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
      answer.body = await readAnswer(request, goal, answer.source, signal);
    }));
  }
  return answers;
}

export async function latestWorkspaceResult(request: Request, goal: string, task: RecordValue, signal: AbortSignal, pin?: RecordValue) {
  const execution = record(task.execution);
  const path = { task_id: text(task.id) }, query = { objective_id: goal };
  let cursor = "";
  const seen = new Set<string>();
  do {
    const page = record((await request("listHyperTaskReports", {
      path, query: { ...query, limit: 50, ...(pin && { report_id: text(pin.id) }), ...(cursor && { cursor }) }, signal,
    })).data);
    if (!Array.isArray(page.items)) throw Error("The report data is unavailable.");
    const report = records(page.items).find(item => item.kind === "result" && item.id && item.digest &&
      number(item.version) > 0 && item.task_id === task.id && item.workspace_id === task.workspace_id &&
      item.run_id === task.run_id && item.generation === execution.generation &&
      item.session_id === task.session_id && (!pin ||
        (item.id === pin.id && item.digest === pin.digest && item.version === pin.version)) && text(item.summary).trim());
    if (report) return report;
    cursor = text(page.next_cursor);
    if (cursor && seen.has(cursor)) throw Error("The report pages changed. Reopen the report.");
    seen.add(cursor);
  } while (cursor);
  return null;
}

export async function pendingWorkspaceResults(request: Request, goal: string, rows: RecordValue[], signal: AbortSignal) {
  const owners = new Map<string, string>();
  for (const row of rows) {
    if (row.state !== "awaiting_evidence" && row.state !== "joint_evidence_required") continue;
    for (const participant of records(row.participants)) {
      if (participant.task_id && participant.workspace_id)
        owners.set(text(participant.task_id), text(participant.workspace_id));
    }
  }
  async function latest(taskId: string, workspace: string) {
    try {
      const task = record((await request("getHyperTask", {
        path: { task_id: taskId }, query: { objective_id: goal }, signal,
      })).data);
      const execution = record(task.execution);
      if (task.id !== taskId || task.workspace_id !== workspace || task.objective_id !== goal ||
          !task.run_id || !task.session_id || !number(execution.generation)) return null;
      const report = await latestWorkspaceResult(request, goal, task, signal);
      return report ? { report, verification: text(record(execution.delivery).verification_status) } : null;
    } catch (error) {
      if (record(error).code !== "resource_not_found") throw error;
      return null;
    }
  }
  const pending = [...owners];
  const results = [];
  for (let i = 0; i < pending.length; i += 4) {
    signal.throwIfAborted();
    const batch = await Promise.all(pending.slice(i, i + 4).map(([id, workspace]) => latest(id, workspace)));
    for (const result of batch) if (result) results.push(result);
  }
  return results;
}
