import { text, type RecordValue } from "../../state/records";
export function applyRequest(proposal: RecordValue, files: RecordValue[]) {
  const accepted = files.filter(
    (file) => file.decision === "accepted" && !file.applied,
  );
  if (!accepted.length)
    throw new Error("Accept at least one unapplied file first.");
  const expected: Record<string, unknown> = {};
  for (const file of accepted) {
    expected[text(file.old_path) || text(file.path)] =
      file.before_state ?? null;
    if (file.old_path) expected[text(file.path)] = null;
  }
  return {
    expected_version: proposal.version,
    changeset_digest: proposal.digest,
    selection: { file_ids: accepted.map((file) => file.id) },
    expected_target_states: expected,
  };
}
