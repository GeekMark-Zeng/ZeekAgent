// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MessageView } from "../src/features/conversation/MessageView";
import { QuestionCard } from "../src/features/conversation/PendingDecisions";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../src/preferences";
import { withQuestionAnswers } from "../src/features/conversation/question-answers";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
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

it("keeps verification decisions readable while retaining the original diagnostic details", () => {
  const [message] = withQuestionAnswers(
    [
      {
        id: "saved",
        role: "user",
        source_ids: ["answer"],
        content_blocks: [
          { type: "text", text: "Finish with the recorded limitations" },
        ],
      },
    ],
    [
      {
        id: "question",
        prompt:
          "Verification remains unchanged. Browser checks are unavailable.",
        input_schema: { "x-zeek-decision": "verification_incomplete" },
      },
    ],
    [{ id: "answer", kind: "answer", question_id: "question" }],
  );
  const { container } = show(<MessageView message={message} />, "zh");
  expect(screen.getByText("\u9a8c\u8bc1\u5c1a\u672a\u5b8c\u6210")).toBeTruthy();
  expect(
    screen.getByText(
      "\u7ed3\u675f\u8fd0\u884c\u5e76\u8bb0\u5f55\u672a\u5b8c\u6210\u7684\u9a8c\u8bc1",
    ),
  ).toBeTruthy();
  expect(screen.queryByText("Finish with the recorded limitations")).toBeNull();
  const details = container.querySelector(".answered-question details");
  expect(details).toBeTruthy();
  expect(details?.hasAttribute("open")).toBe(false);
  expect(
    screen
      .getByText(
        "Verification remains unchanged. Browser checks are unavailable.",
      )
      .closest("details"),
  ).toBe(details);
});

it("localizes a saved verification answer when its original question page is not loaded", () => {
  show(
    <MessageView
      message={{
        id: "saved",
        role: "user",
        content_blocks: [
          {
            type: "text",
            text: "Finish with the recorded limitations",
            data: {
              kind: "question_answer",
              decision_kind: "verification_incomplete",
              prompt: "Original browser diagnostic.",
            },
          },
        ],
      }}
    />,
    "zh",
  );
  expect(
    screen.getByText(
      "\u7ed3\u675f\u8fd0\u884c\u5e76\u8bb0\u5f55\u672a\u5b8c\u6210\u7684\u9a8c\u8bc1",
    ),
  ).toBeTruthy();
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

it("keeps completed Agent actions without per-action timestamps or identity labels", () => {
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
  expect(times).toHaveLength(0);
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
        prompt: "Tests could not finish.",
        input_schema: {
          properties: {
            content_blocks: {
              items: {
                properties: {
                  text: { examples: ["Finish with the recorded limitations"] },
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
      name: "Finish with the recorded limitations",
    }),
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        body: expect.objectContaining({
          input: expect.objectContaining({
            content_blocks: [
              { type: "text", text: "Finish with the recorded limitations" },
            ],
          }),
        }),
      }),
    ),
  );
});
