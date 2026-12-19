import { useEffect, useRef, useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { uploadFile } from "../../../../../packages/desktop-bridge/channel-client";
import { ApprovalCard } from "../conversation/PendingDecisions";
import { Button } from "../../../../../packages/design-system/ui";
import { DataView } from "./DataView";
import { Localized } from "../../../../../packages/design-system/i18n";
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
export function ReconcileOperationButton({
  operation,
  sessionId,
  databaseEpoch,
}: {
  operation: RecordValue;
  sessionId?: string;
  databaseEpoch?: string;
}) {
  const { openAction, notice } = useClient();
  const request = useRef(0);
  const [uploading, setUploading] = useState(false);
  useEffect(() => {
    setUploading(false);
    return () => {
      request.current++;
    };
  }, [sessionId, operation.id, operation.version, databaseEpoch]);
  const resolve = async () => {
    const identity = ++request.current;
    setUploading(true);
    try {
      const response = await uploadFile("evidence", sessionId);
      if (request.current !== identity) return;
      openAction({
        operation: "resolveOperation",
        options: {
          path: { operation_id: text(operation.id) },
          headers: versionHeaders(operation),
        },
        initial: {
          expected_version: operation.version,
          action_digest: operation.action_digest,
          ...(databaseEpoch && { database_epoch: databaseEpoch }),
          outcome: "",
          evidence_artifact_ids: [record(response.data).id],
          note: "",
        },
        lockedFields: [
          "expected_version",
          "action_digest",
          ...(databaseEpoch ? ["database_epoch"] : []),
        ],
        lockVersion: true,
      });
    } catch (error) {
      if (request.current === identity)
        notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (request.current === identity) setUploading(false);
    }
  };
  return (
    <Button
      icon="upload"
      iconOnly={false}
      disabled={uploading}
      onClick={() => void resolve()}
    >
      Attach evidence and reconcile
    </Button>
  );
}

export function OperationResolution({
  operation,
  sessionId,
}: {
  operation: RecordValue;
  sessionId?: string;
}) {
  return (
    <Localized>
      <div className="error-panel">
        <strong>Unknown effect</strong>
        <DataView value={operation.normalized_action} />
        <ReconcileOperationButton operation={operation} sessionId={sessionId} />
      </div>
    </Localized>
  );
}
