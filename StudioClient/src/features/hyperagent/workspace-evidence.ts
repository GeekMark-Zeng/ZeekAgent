import { record, records, type RecordValue } from "../../../packages/client-core/records";

export function peerEvidence(item: RecordValue) {
  if (item.state !== "local_verified") return [];
  const participants = Array.isArray(item.participants) ? records(item.participants) : undefined;
  const primary = item.owner_task_id || record(item.reply).task_id;
  return records(item.peer_evidence).filter(proof =>
    proof.task_id && proof.task_id !== primary && proof.workspace_id && proof.session_id &&
    proof.run_id && typeof proof.generation === "number" && proof.message_id &&
    typeof proof.message_version === "number" && proof.message_digest &&
    (!participants || (item.separate_acceptance === true && participants.some(person =>
      person.task_id === proof.task_id && person.workspace_id === proof.workspace_id))));
}

export function evidenceReply(proof: RecordValue, workspace: RecordValue = proof): RecordValue {
  return {
    kind: "delivery", id: proof.message_id, version: proof.message_version, digest: proof.message_digest,
    workspace_id: workspace.workspace_id, workspace_name: workspace.workspace_name, session_id: proof.session_id,
    task_id: proof.task_id, run_id: proof.run_id, generation: proof.generation,
  };
}
