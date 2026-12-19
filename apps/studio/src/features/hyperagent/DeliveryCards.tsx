import type { ReactNode } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { requirementLabels } from "../../../../../packages/client-core/hyperagent/acceptance-markdown";
import { RequirementText } from "./RequirementText";
import { synthesisLabel, synthesisRequirements } from "../../../../../packages/client-core/hyperagent/synthesis-status";

export function verifiedOutcome(state: string) {
  return state === "local_verified" || state === "joint_verified" || state === "coordinator_verified";
}

function ReviewBadge({ state, label, optional = false }: { state: string; label: string; optional?: boolean }) {
  let icon: IconName = "clock";
  let tone = "muted";
  if (verifiedOutcome(state) || state === "verified") {
    icon = "success";
    tone = "success";
  } else if (["unaccepted", "blocked", "evidence_stale", "joint_evidence_required", "review_required"].includes(state)
    || (state === "unassigned" && !optional)) {
    icon = "warning";
    tone = "attention";
  } else if (state === "reviewing") {
    icon = "activity";
    tone = "active";
  } else if (state === "replaced" || state === "optional_not_delivered") {
    icon = state === "replaced" ? "history" : "skip";
  }
  return <small className="hyper-review-badge" data-tone={tone}><Glyph name={icon} size={13} />{label}</small>;
}

export function DeliveryCard({ requirement, state, optional, origin, children }: {
  requirement: string; state: string; optional?: boolean; origin?: ReactNode; children?: ReactNode;
}) {
  const t = useTranslation();
  const status = t(requirementLabels[state] ?? "Source unavailable");
  return (
    <li className="hyper-card hyper-delivery-card" aria-label={requirement}>
      <div className="hyper-delivery-meta">
        {origin}
        <ReviewBadge state={state} optional={optional}
          label={optional && state !== "replaced" ? t("Optional · {status}").replace("{status}", status) : status} />
      </div>
      <RequirementText value={requirement} />
      {children}
    </li>
  );
}

export function SynthesisCard({ decision }: { decision: RecordValue }) {
  const t = useTranslation();
  const requirements = synthesisRequirements(decision);
  const summary = text(decision.summary);
  return (
    <details className="hyper-card hyper-disclosure-card hyper-synthesis">
      <summary>
        <span className="hyper-synthesis-title"><Glyph name="hyperAgent" size={16} />
          <strong>{t("Coordinator decision · HyperAgent")}</strong>
        </span>
        <ReviewBadge state={text(decision.status)} label={t(synthesisLabel(decision))} />
        <Glyph name="chevron" size={13} className="hyper-disclosure-caret" />
      </summary>
      {summary && <p className="hyper-synthesis-finding" data-no-i18n>{summary}</p>}
      {requirements && <div className="hyper-synthesis-requirements">
        <strong>{t("Requirement")}</strong>
        <RequirementText value={requirements} />
      </div>}
    </details>
  );
}
