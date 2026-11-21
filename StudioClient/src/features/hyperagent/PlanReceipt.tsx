import type { ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";

const planningReasons: Record<string, string> = {
  required_source_route_denied:
    "Earlier messages are restricted to their original model route.",
  coordination_memory_changed: "A coordination preference changed while the model was working.",
  coordination_source_changed: "The original instruction or its designated files changed.",
  dependency_cycle: "The proposed work contains a circular dependency.",
  dependency_target_missing:
    "A prerequisite refers to an outcome outside this plan.",
  duplicate_dependency: "The plan repeated the same prerequisite.",
  dependency_result_missing: "A prerequisite did not specify a deliverable.",
  invalid_planning_response: "The coordinator returned an incomplete plan.",
};

export function planStatus(value: string) {
  if (value === "queued") return "Awaiting coordination";
  if (value === "planning") return "Preparing a proposal";
  if (value === "blocked") return "Coordination needs attention";
  if (value === "proposed") return "Proposal ready";
  if (value === "superseded") return "Included in a later revision";
  return "";
}

export function PlanReceipt({
  receipt,
  children,
}: {
  receipt: RecordValue;
  children?: ReactNode;
}) {
  const t = useTranslation();
  const plan = record(receipt.plan);
  const reason = text(receipt.reason);
  if (!plan.summary && receipt.status !== "blocked") return children ?? null;
  const heading = t(
    plan.summary ? "Proposed work" : "Coordination needs attention",
  );
  const model = text(receipt.model_ref);
  const provider = text(receipt.provider_name);
  const modelName = model.slice(model.indexOf("/") + 1);
  return (
    <section className="hyper-plan" aria-label={heading}>
      <header>
        <Glyph name={plan.summary ? "tower" : "warning"} size={16} />
        <strong>{heading}</strong>
        {model && (
          <span data-no-i18n title={model}>
            {provider ? `${modelName} · ${provider}` : modelName}
          </span>
        )}
      </header>
      {plan.summary ? (
        <>
          <p data-no-i18n>{text(plan.summary)}</p>
          {children ?? (
            <ul>
              {records(plan.proposals).map((proposal, index) => (
                <li key={index} data-no-i18n>
                  {text(proposal.outcome)}
                  {!!text(proposal.workspace_reference) && (
                    <small>{text(proposal.workspace_reference)}</small>
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p>
          {t(
            planningReasons[reason] ||
              "Check the coordination model and its provider.",
          )}
          {reason && <small data-no-i18n>{reason}</small>}
        </p>
      )}
    </section>
  );
}
