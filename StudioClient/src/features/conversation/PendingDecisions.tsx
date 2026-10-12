import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  number,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { request } from "../../bridge/channel-client";
import { Button, Glyph } from "../../ui";
import { CodeBlock, MarkdownMessage } from "../../MarkdownMessage";
import { SchemaFields } from "../shared/SchemaFields";
import { defaultValue } from "../../contracts/schema-tools";
import { Localized } from "../../i18n";
import { commandPresentation } from "./tool-presentation";
export function ApprovalCard({ approval }: { approval: RecordValue }) {
  const { api, notice, openAction } = useClient();
  const [busy, setBusy] = useState(false);
  const action = record(approval.normalized_action);
  const commandArgs = record(action.arguments);
  const shellCommand =
    action.tool === "run_shell"
      ? commandPresentation(commandArgs, action.argv)
      : undefined;
  const outsideAccess =
    !!shellCommand &&
    (action.sandbox_permissions === "require_escalated" ||
      action.execution_scope === "native");
  const justification =
    text(action.justification) || text(commandArgs.justification);
  const decisions = Array.isArray(approval.allowed_decisions)
    ? approval.allowed_decisions
    : [];
  const decide = async (decision: string) => {
    setBusy(true);
    try {
      await request("decideApproval", {
        path: { approval_id: text(approval.id) },
        headers: versionHeaders(approval),
        body: {
          expected_version: number(approval.version),
          decision,
          action_digest: approval.action_digest,
          grant_scope: "none",
        },
      });
      api.refresh();
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="approval">
        <div className="approval-heading">
          <strong>
            <Glyph name="warning" />
            Approval required
          </strong>
          <span>{approval.high_risk ? "High risk · Once" : "Once"}</span>
        </div>
        {shellCommand ? (
          <>
            {outsideAccess && (
              <p>
                <strong>Access beyond the workspace</strong>
                <br />
                This command can access files or the network outside the
                workspace. Approval applies to this command only.
              </p>
            )}
            {justification && <p data-no-i18n>{justification}</p>}
            <CodeBlock
              language={shellCommand.language}
              code={shellCommand.code}
            />
            <p>
              <span>Working directory</span>{" "}
              <code>
                {text(action.resolved_cwd) || text(commandArgs.cwd, ".")}
              </code>
            </p>
            <details>
              <summary>Request details</summary>
              <CodeBlock
                language="json"
                code={JSON.stringify(
                  { action, target: approval.target },
                  null,
                  2,
                )}
              />
            </details>
          </>
        ) : (
          <>
            <CodeBlock
              language={action.command ? "bash" : "json"}
              code={text(action.command) || JSON.stringify(action, null, 2)}
            />
            <p>{JSON.stringify(approval.target)}</p>
          </>
        )}
        <div className="approval-actions">
          <Button
            primary
            disabled={busy || !decisions.includes("approve")}
            onClick={() => void decide("approve")}
          >
            Approve once
          </Button>
          <Button
            disabled={busy || !decisions.includes("reject")}
            onClick={() => void decide("reject")}
          >
            Reject
          </Button>
          {decisions.includes("edit") && (
            <Button
              icon="edit"
              onClick={() =>
                openAction({
                  operation: "decideApproval",
                  options: {
                    path: { approval_id: text(approval.id) },
                    headers: versionHeaders(approval),
                  },
                  initial: {
                    expected_version: approval.version,
                    decision: "edit",
                    action_digest: approval.action_digest,
                    edited_args: approval.editable_args,
                    grant_scope: "none",
                  },
                })
              }
            >
              Edit command
            </Button>
          )}
          {Array.isArray(approval.allowed_grant_scopes) &&
            approval.allowed_grant_scopes.some((v) => v !== "none") && (
              <Button
                icon="shield"
                onClick={() =>
                  openAction({
                    operation: "decideApproval",
                    options: {
                      path: { approval_id: text(approval.id) },
                      headers: versionHeaders(approval),
                    },
                    initial: {
                      expected_version: approval.version,
                      decision: "approve",
                      action_digest: approval.action_digest,
                      grant_scope: "none",
                    },
                  })
                }
              >
                Grant scope
              </Button>
            )}
        </div>
      </div>
    </Localized>
  );
}
export function QuestionCard({
  question,
  run,
}: {
  question: RecordValue;
  run: RecordValue;
}) {
  const schema = record(question.input_schema);
  const examples = record(
    record(record(record(schema.properties).content_blocks).items).properties,
  ).text;
  const choices = Array.isArray(record(examples).examples)
    ? (record(examples).examples as unknown[]).filter(
        (value): value is string => typeof value === "string",
      )
    : [];
  const verification =
    schema["x-zeek-decision"] === "verification_incomplete" ||
    (text(question.prompt).startsWith("Verification ") &&
      choices.includes("Finish with the recorded limitations"));
  const panel = useRef<HTMLDivElement>(null);
  const structured =
    schema["x-zeek-mcp-resume-schema"] ||
    schema["x-zeek-workflow-resume-schema"];
  const [answer, setAnswer] = useState<unknown>(() =>
    structured ? defaultValue(structured) : "",
  );
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const { api, notice } = useClient();
  const submit = async (selection?: string) => {
    if (pending.current) return;
    const invalid = [
      ...(panel.current?.querySelectorAll<
        HTMLInputElement | HTMLTextAreaElement
      >("input, textarea") || []),
    ].find((input) => !input.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    pending.current = true;
    setBusy(true);
    try {
      await request("submitRunInput", {
        path: { run_id: text(run.id) },
        headers: versionHeaders(run),
        body: {
          kind: "answer",
          question_id: question.id,
          expected_generation: number(run.generation),
          input: {
            content_blocks: [
              {
                type: "text",
                text:
                  selection ??
                  (structured ? JSON.stringify(answer) : String(answer)),
              },
            ],
            attachments: [],
            mentioned_agents: [],
          },
        },
      });
      api.refresh();
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="question-card" ref={panel}>
        <div className="decision-heading">
          <Glyph name="warning" size={18} />
          <strong>
            {verification ? "Verification needs attention" : "Input required"}
          </strong>
        </div>
        {verification ? (
          <>
            <p>
              The work is saved, but some checks could not be completed.
              Finishing keeps the results and records the unverified checks.
            </p>
            <p className="muted small">
              To run the checks again, finish this run, adjust session
              permissions or the required environment, then ask the agent to
              verify again.
            </p>
            <details>
              <summary>Why verification stopped</summary>
              <MarkdownMessage text={text(question.prompt)} />
            </details>
          </>
        ) : (
          <MarkdownMessage text={text(question.prompt)} />
        )}
        {!structured && choices.length > 0 && (
          <div className="decision-actions">
            {choices.map((choice) => (
              <Button
                key={choice}
                primary={
                  verification &&
                  choice === "Finish with the recorded limitations"
                }
                disabled={busy}
                onClick={() => void submit(choice)}
              >
                {choice}
              </Button>
            ))}
          </div>
        )}
        {structured ? (
          <SchemaFields
            schema={structured}
            value={answer}
            onChange={setAnswer}
            label="Your answer"
          />
        ) : !verification ? (
          <textarea
            aria-label="Your answer"
            value={String(answer)}
            onChange={(e) => setAnswer(e.target.value)}
          />
        ) : null}
        {!verification && (
          <div className="decision-actions">
            <Button
              primary
              disabled={busy || (!structured && !String(answer).trim())}
              onClick={() => void submit()}
            >
              Submit answer
            </Button>
          </div>
        )}
      </div>
    </Localized>
  );
}
