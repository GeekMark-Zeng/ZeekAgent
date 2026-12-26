// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState, type ComponentProps } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  uploadFile: vi.fn(),
  downloadFile: vi.fn(),
  openExternal: vi.fn(),
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { ApprovalContinuation } from "../../apps/studio/src/features/conversation/ApprovalContinuation";
import {
  ApprovalCard,
  QuestionCard,
} from "../../apps/studio/src/features/conversation/PendingDecisions";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../../packages/design-system/i18n";
const t = (label: string) => translate(label, "zh-CN");
function ComposerWithToolbar(props: ComponentProps<typeof Composer>) {
  const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(
    null,
  );
  return (
    <>
      <div ref={setToolbarTarget} />
      <Composer {...props} toolbarTarget={toolbarTarget} />
    </>
  );
}
beforeEach(() =>
  bridge.request.mockImplementation(async (operation) => ({
    status: 202,
    headers: {},
    data:
      operation === "getWorkspaceAvailability"
        ? { status: "available" }
        : { run_id: "accepted-run" },
  })),
);
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
it("queues a new turn without changing the displayed active run", async () => {
  const onRun = vi.fn();
  render(
    <ClientTestContext value={clientContext()}>
      <ComposerWithToolbar
        session={{ id: "s1", model_ref: "p/m", workspace_id: "ws" }}
        run={{ id: "r1", version: 7, generation: 3, status: "running" }}
        onRun={onRun}
      />
    </ClientTestContext>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: t("Message") }), {
    target: { value: "Follow up" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: t("Message action while running") }),
  );
  fireEvent.click(screen.getByRole("option", { name: t("Queue") }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "getWorkspaceAvailability",
      expect.anything(),
    ),
  );
  fireEvent.keyDown(screen.getByRole("textbox", { name: t("Message") }), {
    key: "Enter",
  });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        path: { session_id: "s1" },
        body: expect.objectContaining({
          model_ref: "p/m",
          busy_action: "queue",
        }),
      }),
    ),
  );
  expect(onRun).not.toHaveBeenCalled();
});
it("binds steering to the active run version and generation", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <Composer
        session={{ id: "s1" }}
        run={{ id: "r1", version: 7, generation: 3, status: "running" }}
        onRun={vi.fn()}
      />
    </ClientTestContext>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: t("Message") }), {
    target: { value: "Keep the public API stable" },
  });
  fireEvent.keyDown(screen.getByRole("textbox", { name: t("Message") }), {
    key: "Enter",
  });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        path: { run_id: "r1" },
        headers: { "If-Match": '"7"' },
        body: expect.objectContaining({
          kind: "steer",
          expected_generation: 3,
        }),
      }),
    ),
  );
});
it("approves only the rendered action digest without creating a reusable grant", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <ApprovalCard
        approval={{
          id: "ap1",
          version: 4,
          request_version: 7,
          action_digest: "sha256:frozen",
          normalized_action: { command: "test" },
          allowed_decisions: ["approve", "reject"],
          allowed_grant_scopes: ["none"],
          high_risk: true,
        }}
      />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("button", { name: t("Approve once") }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("decideApproval", {
      path: { approval_id: "ap1" },
      headers: { "If-Match": '"4"' },
      body: {
        expected_version: 7,
        decision: "approve",
        action_digest: "sha256:frozen",
        grant_scope: "none",
      },
    }),
  );
});
it.each([
  ["running", 7, "Waiting for checkpoint verification"],
  ["succeeded", 7, "Continuation admitted"],
  ["succeeded", 8, "Continuation needs review"],
])(
  "shows the recorded decision and its own continuation status (%s, %i)",
  async (status, version, label) => {
    bridge.request.mockResolvedValue({
      status: 200,
      data: {
        id: "job-1",
        kind: "approval_continuation",
        run_id: "r1",
        status,
        result: {
          kind: "approval_continuation",
          checkpoint_id: "checkpoint-1",
          approval_id: "ap1",
          approval_version: version,
          run_id: "r1",
          generation: 2,
        },
      },
    });
    render(
      <ClientTestContext value={clientContext()}>
        <ApprovalContinuation
          generation={2}
          approvals={[
            {
              id: "ap1",
              version: 7,
              run_id: "r1",
              generation: 2,
              status: "approved",
              continuation_job_id: "job-1",
            },
          ]}
        />
      </ClientTestContext>,
    );
    expect(await screen.findByText(t(String(label)))).toBeTruthy();
    expect(screen.getByText(t("Approval recorded"))).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: t("Approve once") }),
    ).toBeNull();
  },
);
it("answers the specific persistent question without adding specialist mentions", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <QuestionCard
        question={{
          id: "q1",
          prompt: "Choose the target",
          input_schema: { type: "object" },
        }}
        run={{ id: "r1", version: 9, generation: 2 }}
      />
    </ClientTestContext>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: t("Your answer") }), {
    target: { value: "Use the staging target" },
  });
  fireEvent.click(screen.getByRole("button", { name: t("Submit answer") }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        body: {
          kind: "answer",
          question_id: "q1",
          expected_generation: 2,
          input: {
            content_blocks: [{ type: "text", text: "Use the staging target" }],
            attachments: [],
            mentioned_agents: [],
          },
        },
      }),
    ),
  );
});

it("explains an escalated command with its reason and concrete working directory", () => {
  const { container } = render(
    <ClientTestContext value={clientContext()}>
      <ApprovalCard
        approval={{
          id: "shell-approval",
          version: 1,
          action_digest: "sha256:command",
          normalized_action: {
            tool: "run_shell",
            arguments: {
              command: "npm install",
              cwd: ".",
              shell: "powershell",
            },
            execution_scope: "native",
            sandbox_permissions: "require_escalated",
            justification: "Download the test dependencies to run the checks.",
            resolved_cwd: "C:/Projects/Game",
          },
          allowed_decisions: ["approve", "reject"],
          allowed_grant_scopes: ["none"],
          high_risk: true,
        }}
      />
    </ClientTestContext>,
  );
  expect(screen.getByText(t("Access beyond the workspace"))).toBeTruthy();
  expect(
    screen.getByText("Download the test dependencies to run the checks."),
  ).toBeTruthy();
  expect(screen.getByText("C:/Projects/Game")).toBeTruthy();
  expect(container.querySelector("code")?.textContent).toBe("npm install");
  expect(screen.getByText(t("Request details"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: t("Grant scope") })).toBeNull();
});

it.each([{ tool: "run_shell" }, { tool: "run_command", adapter: "run_shell" }])(
  "shows the resolved direct program and literal argv before approving host access through $tool",
  async (action) => {
    const argv = ["-e", "console.log('$HOME && `literal`')", "space value", ""];
    const { container } = render(
      <ClientTestContext value={clientContext()}>
        <ApprovalCard
          approval={{
            id: "direct-approval",
            version: 2,
            request_version: 2,
            action_digest: "sha256:exact-direct-command",
            normalized_action: {
              ...action,
              arguments: { program: "node", argv, cwd: "." },
              argv: ["C:/Program Files/nodejs/node.exe", ...argv],
              execution_scope: "native",
              justification: "Run the requested external check.",
              resolved_cwd: "C:/Projects/Game",
            },
            allowed_decisions: ["approve", "reject"],
            allowed_grant_scopes: ["none"],
            high_risk: true,
          }}
        />
      </ClientTestContext>,
    );
    expect(screen.getByText(t("Access beyond the workspace"))).toBeTruthy();
    expect(screen.getByText("C:/Projects/Game")).toBeTruthy();
    expect(screen.getByText("Run the requested external check.")).toBeTruthy();
    expect(JSON.parse(container.querySelector("code")!.textContent!)).toEqual({
      program: "C:/Program Files/nodejs/node.exe",
      argv,
    });
    fireEvent.click(screen.getByRole("button", { name: t("Approve once") }));
    await waitFor(() =>
      expect(bridge.request).toHaveBeenCalledWith("decideApproval", {
        path: { approval_id: "direct-approval" },
        headers: { "If-Match": '"2"' },
        body: {
          expected_version: 2,
          decision: "approve",
          action_digest: "sha256:exact-direct-command",
          grant_scope: "none",
        },
      }),
    );
  },
);
