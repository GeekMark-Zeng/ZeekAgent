import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { RunningSpinner } from "../conversation/RunningSpinner";
import { CopyTextButton } from "../shared/CopyTextButton";
import { directoryStatuses } from "./directory-status";
const reasons: Record<string, string> = {
  directory_missing: "The requested directory does not exist.",
  parent_missing: "The parent directory does not exist.",
  not_directory: "The selected path points to a file.",
  service_storage: "Choose a directory outside private service storage.",
  directory_changed: "The directory or its parent changed since the request.",
  target_changed: "The project now has a different workspace selection.",
  invalid_root: "Enter a full path or specify the base directory.",
  operation_result_unknown:
    "Review the earlier creation attempt before continuing.",
};

export function WorkspaceRegistrationReceipt({ item }: { item: RecordValue }) {
  const { api, startSessionDraft } = useClient();
  const t = useTranslation();
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");
  const mounted = useRef(false);
  const inFlight = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const path = text(item.root_path);
  const workspace = text(item.workspace_id);
  const status = text(item.status);
  const state =
    directoryStatuses[status === "succeeded" ? text(item.outcome) : status];
  const done = state?.tone === "success" && status === "succeeded";
  const busy = status === "running" || status === "cancelling";
  const problem = status === "failed" || status === "recovery_required";
  const title = t(state?.label ?? "Workspace directory");
  const explanation = reasons[text(item.reason)] || text(item.message);

  async function openDraft() {
    if (inFlight.current || !workspace || !done) return;
    inFlight.current = true;
    setOpening(true);
    setError("");
    try {
      const options = { path: { workspace_id: workspace } };
      const [live, availability] = (
        await Promise.all([
          api.read("getWorkspace", options, true),
          api.read("getWorkspaceAvailability", options, true),
        ])
      ).map(record);
      if (
        live.id !== workspace ||
        live.root_path !== path ||
        live.archived ||
        live.deleted_at ||
        availability.workspace_id !== workspace ||
        availability.root_path !== path ||
        availability.status !== "available" ||
        availability.workspace_version !== live.version
      )
        throw Error(t("This workspace is no longer available at this path."));
      if (mounted.current) startSessionDraft(workspace);
    } catch (failure) {
      if (mounted.current)
        setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      inFlight.current = false;
      if (mounted.current) setOpening(false);
    }
  }

  return (
    <div className="hyper-directory-receipt" data-state={state?.tone}>
      {busy ? (
        <RunningSpinner className="hyper-spinning" label={title} size={18} />
      ) : (
        <Glyph name={state?.icon ?? "folder"} size={18} />
      )}
      <div className="hyper-directory-receipt-body">
        <strong>{title}</strong>
        <bdi dir="ltr" className="hyper-directory-receipt-path" data-no-i18n>
          {path}
        </bdi>
        {problem && explanation && <p>{t(explanation)}</p>}
        {done && workspace && (
          <button
            className="text-button"
            type="button"
            disabled={opening}
            onClick={() => void openDraft()}
          >
            <Glyph name="newSession" size={13} />
            {t("Start a conversation here")}
          </button>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
      <CopyTextButton content={path} label="Copy directory path" />
    </div>
  );
}
