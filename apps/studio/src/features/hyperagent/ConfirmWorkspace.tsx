import { useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import type { OpenNoticeObjective } from "./coordination-notices";
import { resolveWorkspaceChoice, workspaceReply } from "./WorkspaceTargets";

export function ConfirmWorkspace({ choice, candidate, epoch, openObjective, batch }: {
  choice: RecordValue; candidate: RecordValue; epoch: string; openObjective: OpenNoticeObjective;
  batch?: boolean;
}) {
  const t = useTranslation();
  const { api, connected } = useClient();
  const request = useRef({ busy: false, key: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const goal = text(choice.objective_id);
  async function confirm() {
    if (!connected || request.current.busy) return;
    request.current.busy = true;
    request.current.key ||= crypto.randomUUID();
    setBusy(true);
    setError("");
    try {
      // Confirm only the displayed version. Keep the draft and chat turn untouched.
      await resolveWorkspaceChoice(api, goal, epoch, workspaceReply(choice, "answer"),
        text(candidate.id), request.current.key);
    } catch (failure) {
      request.current.busy = false;
      setBusy(false);
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }
  return <div className="hyper-target-request">
    <span>{t("Should I start in {workspace}?").replace("{workspace}", () => text(candidate.name))}</span>
    {batch && !!choice.outcome && <span className="hyper-confirm-description" data-no-i18n
      title={text(choice.outcome)}>{text(choice.outcome)}</span>}
    <span data-no-i18n>{text(candidate.root_path)}</span>
    <div className="hyper-confirm-actions">
      <Button type="button" icon="check" primary disabled={busy || !connected} onClick={() => void confirm()}>
        {t("Confirm workspace")}
      </Button>
      <button className="text-button hyper-reply-link" type="button" disabled={busy}
        onClick={() => openObjective(goal, { kind: "target", id: text(choice.id) })}>
        {t("Workspace details")}
      </button>
    </div>
    {error && <div role="alert">{t(error)}</div>}
  </div>;
}
