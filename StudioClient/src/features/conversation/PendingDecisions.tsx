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
export function ApprovalCard({ approval }: { approval: RecordValue }) {
  const { api, notice, openAction } = useClient();
  const [busy, setBusy] = useState(false);
  const action = record(approval.normalized_action);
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
        <CodeBlock
          language={action.command ? "bash" : "json"}
          code={text(action.command) || JSON.stringify(action, null, 2)}
        />
        <p>{JSON.stringify(approval.target)}</p>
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
  const panel = useRef<HTMLDivElement>(null);
  const structured =
    schema["x-zeek-mcp-resume-schema"] ||
    schema["x-zeek-workflow-resume-schema"];
  const [answer, setAnswer] = useState<unknown>(() =>
    structured ? defaultValue(structured) : "",
  );
  const [busy, setBusy] = useState(false);
  const { api, notice } = useClient();
  const submit = async () => {
    const invalid = [
      ...(panel.current?.querySelectorAll<
        HTMLInputElement | HTMLTextAreaElement
      >("input, textarea") || []),
    ].find((input) => !input.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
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
                text: structured ? JSON.stringify(answer) : String(answer),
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
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="question-card" ref={panel}>
        <strong>Input required</strong>
        <MarkdownMessage text={text(question.prompt)} />
        {structured ? (
          <SchemaFields
            schema={structured}
            value={answer}
            onChange={setAnswer}
            label="Your answer"
          />
        ) : (
          <textarea
            aria-label="Your answer"
            value={String(answer)}
            onChange={(e) => setAnswer(e.target.value)}
          />
        )}
        <Button
          primary
          disabled={busy || (!structured && !String(answer).trim())}
          onClick={() => void submit()}
        >
          Submit answer
        </Button>
      </div>
    </Localized>
  );
}
