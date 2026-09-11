import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { uploadFile } from "../../bridge/channel-client";
import { ApprovalCard } from "../conversation/PendingDecisions";
import { Button } from "../../ui";
import { DataView } from "./DataView";
import { Localized } from "../../i18n";
export function ApprovalById({ id }: { id: string }) {
  const query = useQuery("getApproval", { path: { approval_id: id } }, !!id);
  return query.row.status === "pending" ? (
    <ApprovalCard approval={query.row} />
  ) : query.error ? (
    <p className="error-panel">{query.error.message}</p>
  ) : (
    <DataView value={query.data} />
  );
}
export function OperationResolution({
  operation,
  sessionId,
}: {
  operation: RecordValue;
  sessionId?: string;
}) {
  const { openAction, notice } = useClient();
  const resolve = async () => {
    try {
      const response = await uploadFile("evidence", sessionId);
      openAction({
        operation: "resolveOperation",
        options: {
          path: { operation_id: text(operation.id) },
          headers: versionHeaders(operation),
        },
        initial: {
          expected_version: operation.version,
          action_digest: operation.action_digest,
          outcome: "confirmed_not_executed",
          evidence_artifact_ids: [record(response.data).id],
          note: "",
        },
        lockedFields: ["expected_version", "action_digest"],
        lockVersion: true,
      });
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  return (
    <Localized>
      <div className="error-panel">
        <strong>Unknown effect</strong>
        <DataView value={operation.normalized_action} />
        <Button icon="upload" onClick={() => void resolve()}>
          Attach evidence and reconcile
        </Button>
      </div>
    </Localized>
  );
}
