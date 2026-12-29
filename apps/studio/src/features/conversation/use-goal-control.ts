import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  items,
  number,
  record,
  stableKey,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import type { GoalAction } from "../../../../../packages/client-core/conversation/goal-command";

const draftGoals = new Set<string>();
const draftTargets = new Map<string, RecordValue>();
const commandIds = new Map<string, string>();

export function useGoalControl(
  session: RecordValue,
  run: RecordValue,
  scope: string,
) {
  const { api, connected, notice } = useClient();
  const t = useTranslation();
  const sessionId = text(session.id);
  const options = { path: { session_id: sessionId } };
  const tasks = useQuery(
    "listSessionDevelopments",
    options,
    !!sessionId && !!run.development_id,
  );
  const target = tasks.rows.find((item) => item.id === run.development_id);
  const active =
    target && !["completed", "cancelled"].includes(text(target.status))
      ? target
      : undefined;
  const [confirmed, setConfirmed] = useState<RecordValue>({});
  const savedPolicy = record(active?.verification_policy);
  const policy =
    confirmed.scope === scope &&
    confirmed.development_id === active?.id &&
    number(record(confirmed.policy).revision) > number(savedPolicy.revision)
      ? record(confirmed.policy)
      : savedPolicy;
  const [, update] = useState(0);
  const [pendingScope, setPendingScope] = useState("");
  const pending = useRef(false);
  const current = useRef(scope);
  current.current = scope;
  useEffect(() => {
    if (sessionId && run.development_id)
      void api.read("listSessionDevelopments", options, true).catch(() => {});
  }, [api, sessionId, run.id, run.status, run.generation]);
  const enabled = active ? policy.strategy === "goal" : draftGoals.has(scope);
  const enableDraft = () => {
    draftGoals.add(scope);
    if (target)
      draftTargets.set(scope, {
        development_id: target.id,
        expected_revision: number(
          record(target.verification_policy).revision,
        ),
      });
    update((value) => value + 1);
    notice(t("Goal is ready for the next task."));
  };
  const command = async (action: GoalAction) => {
    if (pending.current || !connected) return;
    if (run.development_id && (!tasks.loaded || tasks.error))
      throw new Error(t("Task policy is still loading. Please try again."));
    const commandTarget =
      action === "status" && !draftGoals.has(scope) ? target : active;
    if (!commandTarget) {
      if (action === "on") return enableDraft();
      if (action === "off") {
        draftGoals.delete(scope);
        draftTargets.delete(scope);
      }
      update((value) => value + 1);
      notice(
        t(
          draftGoals.has(scope)
            ? "Goal is ready for the next task."
            : "Goal is off.",
        ),
      );
      return;
    }
    const started = scope;
    pending.current = true;
    setPendingScope(started);
    try {
      const body = {
        name: "goal",
        session_id: sessionId,
        args: {
          development_id: commandTarget.id,
          action,
          ...(action !== "status"
            ? {
                run_id: run.id,
                expected_generation: number(run.generation, 1),
                expected_policy_revision: number(policy.revision),
              }
            : {}),
        },
      };
      const identity = stableKey({ scope, body });
      if (!commandIds.has(identity))
        commandIds.set(identity, crypto.randomUUID());
      const response = await api.mutate("executeCommand", {
        body,
        requestId:
          action === "status" ? crypto.randomUUID() : commandIds.get(identity),
      });
      if (current.current !== started) return;
      const value = record(record(response.data).data);
      const inventory = api.snapshot(api.key("listSessionDevelopments", options)).data;
      const latest = items(inventory).find(item => item.id === commandTarget.id);
      if (action !== "status" && number(record(latest?.verification_policy).revision) >
        number(record(value.policy).revision)) return;
      setConfirmed({
        scope: started,
        development_id: commandTarget.id,
        policy: value.policy,
      });
      if (action === "status") {
        const progress = record(value.progress);
        notice(
          `${t("Goal status")}: ${record(value.policy).strategy === "goal" ? "Goal" : t("Standard")} · ` +
            `${number(value.admissions_used)} ${t("independent reviews")}` +
            (number(progress.total)
              ? ` · ${number(progress.passed)}/${number(progress.total)} ${t("verified items")}`
              : ""),
        );
        return;
      }
      notice(
        t(
          record(value.policy).strategy === "goal" &&
            value.effective_at === "next_explicit_task"
            ? "Goal is ready for the next task."
            : record(value.policy).strategy === "goal"
              ? "Goal is enabled for this task."
              : "Goal is off.",
        ),
      );
    } catch (error) {
      if (current.current === started) {
        notice(error instanceof Error ? error.message : String(error));
        void api.read("listSessionDevelopments", options, true).catch(() => {});
      }
      throw error;
    } finally {
      pending.current = false;
      setPendingScope("");
    }
  };
  return {
    enabled,
    enableDraft: connected && !pendingScope && !active && !enabled &&
      (!run.development_id || (target && tasks.loaded && !tasks.error)) ? enableDraft : undefined,
    pending: pendingScope === scope,
    hint: t(
      active
        ? "Goal continues independent verification while progress is made."
        : "Goal uses Standard mode for the next task.",
    ),
    draftStrategy: !active && draftGoals.has(scope) ? "goal" : undefined,
    draftTarget:
      !active && draftGoals.has(scope) ? draftTargets.get(scope) : undefined,
    command,
    resetDraft: () => {
      draftGoals.delete(scope);
      draftTargets.delete(scope);
      update((value) => value + 1);
    },
  };
}
