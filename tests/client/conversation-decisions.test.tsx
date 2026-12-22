// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MessageView } from "../../apps/studio/src/features/conversation/MessageView";
import { QuestionCard } from "../../apps/studio/src/features/conversation/PendingDecisions";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { withQuestionAnswers } from "../../packages/client-core/conversation/question-answers";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function show(content: React.ReactNode, language = "en") {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language }));
  const context = clientContext();
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {} });
  return render(
    <PreferencesProvider>
      <ClientTestContext value={context}>{content}</ClientTestContext>
    </PreferencesProvider>,
  );
}

it("retains a historical system decision answer without its diagnostic prompt or disclosure", () => {
  const { container } = show(
    <MessageView
      message={{
        id: "saved",
        role: "user",
        content_blocks: [
          {
            type: "text",
            text: "Keep the saved result.",
            data: {
              kind: "question_answer",
              decision_kind: "system_notice",
              prompt: "Long internal diagnostic.",
            },
          },
        ],
      }}
    />,
  );
  expect(screen.getByText("Keep the saved result.")).toBeTruthy();
  expect(screen.queryByText("Long internal diagnostic.")).toBeNull();
  expect(container.querySelector("details")).toBeNull();
  expect(container.querySelector("blockquote")).toBeNull();
});

it("resolves historical decision metadata from the saved question without replaying its prompt", () => {
  const [message] = withQuestionAnswers(
    [
      {
        id: "saved",
        role: "user",
        source_ids: ["input"],
        content_blocks: [{ type: "text", text: "Keep the result." }],
      },
    ],
    [
      {
        id: "question",
        prompt: "Internal diagnostic from a retired decision.",
        input_schema: { "x-zeek-decision": "retired_notice" },
      },
    ],
    [{ id: "input", kind: "answer", question_id: "question" }],
  );
  show(<MessageView message={message} />);
  expect(screen.getByText("Keep the result.")).toBeTruthy();
  expect(
    screen.queryByText("Internal diagnostic from a retired decision."),
  ).toBeNull();
});

it("retains active task-constraint and stalled-task questions beside their answers", () => {
  for (const kind of ["task_constraint", "implementation_stalled"]) {
    const [message] = withQuestionAnswers(
      [
        {
          id: kind,
          role: "user",
          source_ids: [kind],
          content_blocks: [{ type: "text", text: "Use this scope." }],
        },
      ],
      [
        {
          id: "question",
          prompt: "Confirm the affected files?",
          input_schema: { "x-zeek-decision": kind },
        },
      ],
      [{ id: kind, kind: "answer", question_id: "question" }],
    );
    const view = show(<MessageView message={message} />);
    expect(screen.getByText("Confirm the affected files?")).toBeTruthy();
    expect(screen.getByText("Use this scope.")).toBeTruthy();
    view.unmount();
  }
});

it("shows the original question together with the saved user answer", () => {
  const { container } = show(
    <MessageView
      message={{
        id: "answer-message",
        role: "user",
        status: "completed",
        content_blocks: [
          {
            type: "text",
            text: "Finish with this version.",
            data: {
              kind: "question_answer",
              question_id: "question",
              prompt: "Continue testing or finish?",
            },
          },
        ],
      }}
    />,
  );
  expect(screen.getByText("Continue testing or finish?")).toBeTruthy();
  expect(screen.getByText("Finish with this version.")).toBeTruthy();
  expect(container.querySelector(".message.user")).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "Copy message" })).toHaveLength(
    1,
  );
});

it("renders user and agent messages without role-dependent avatars", () => {
  const { container } = show(
    <>
      {["user", "assistant", "tool"].map((role) => (
        <MessageView
          key={role}
          message={{
            id: role,
            role,
            agent_name: "builtin:tester",
            content_blocks: [{ type: "text", text: "Result" }],
          }}
        />
      ))}
    </>,
  );
  expect(container.querySelectorAll(".message")).toHaveLength(3);
  expect(container.querySelector(".avatar")).toBeNull();
});

it("dates completed assistant messages but omits tool timestamps and identity labels", () => {
  const createdAt = "2026-09-20T00:58:00Z";
  const { container } = show(
    <>
      {[
        { role: "assistant", agent_name: "builtin:build" },
        { role: "tool", agent_name: "builtin:tester" },
        { role: "assistant" },
      ].map((author, index) => (
        <MessageView
          key={index}
          message={{
            id: `m${index}`,
            ...author,
            created_at: createdAt,
            session_id: "s1",
            status: "completed",
            content_blocks: [{ type: "text", text: "Task output" }],
          }}
        />
      ))}
    </>,
  );
  expect(screen.queryByText("builtin:build")).toBeNull();
  expect(screen.queryByText("builtin:tester")).toBeNull();
  expect(screen.queryByText("ZeekAgent")).toBeNull();
  const times = [...container.querySelectorAll("time")];
  expect(times.map(node => node.dateTime)).toEqual([createdAt, createdAt]);
  expect(container.querySelector(".message.tool time")).toBeNull();
  expect(
    screen.getAllByRole("button", { name: "Fork from message" }),
  ).toHaveLength(2);
  expect(screen.getAllByText("Task output")).toHaveLength(3);
});

it("submits a suggested answer without making the user type it again", async () => {
  show(
    <QuestionCard
      run={{ id: "r1", generation: 2, version: 4 }}
      question={{
        id: "q1",
        prompt: "Which theme should the page use?",
        input_schema: {
          properties: {
            content_blocks: {
              items: {
                properties: {
                  text: { examples: ["Dark theme"] },
                },
              },
            },
          },
        },
      }}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "Dark theme",
    }),
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        body: expect.objectContaining({
          input: expect.objectContaining({
            content_blocks: [{ type: "text", text: "Dark theme" }],
          }),
        }),
      }),
    ),
  );
});

it("requires an explicit MCP confirmation to expose and submit a form value", async () => {
  const object = (properties: Record<string, unknown>) => ({
    type: "object",
    required: Object.keys(properties),
    additionalProperties: false,
    properties,
  });
  const decision = {
    discriminator: { propertyName: "action" },
    oneOf: [
      { ...object({ action: { const: "decline" } }), title: "Reject" },
      { ...object({ action: { const: "cancel" } }), title: "Cancel" },
      {
        ...object({
          action: { const: "accept" },
          content: object({ value: { type: "string", minLength: 1 } }),
        }),
        title: "Confirm",
      },
    ],
  };
  show(
    <QuestionCard
      run={{ id: "run", generation: 3, version: 5 }}
      question={{
        id: "form",
        prompt: "Choose a label.",
        input_schema: {
          "x-zeek-mcp-round": "round",
          "x-zeek-mcp-resume-schema": object({
            responses: object({ label: decision }),
          }),
        },
      }}
    />,
  );
  expect(screen.queryByRole("textbox")).toBeNull();
  const picker = screen.getByRole("button", { name: "Label" });
  expect(picker.textContent).toContain("Reject");
  fireEvent.click(picker);
  fireEvent.click(screen.getByRole("option", { name: "Confirm" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Value" }), {
    target: { value: "amber" },
  });
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        path: { run_id: "run" },
        body: expect.objectContaining({
          question_id: "form",
          expected_generation: 3,
          input: expect.objectContaining({
            content_blocks: [
              {
                type: "text",
                text: JSON.stringify({
                  responses: {
                    label: { action: "accept", content: { value: "amber" } },
                  },
                }),
              },
            ],
          }),
        }),
      }),
    ),
  );
});
