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

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function show(content: React.ReactNode) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {} });
  return render(
    <PreferencesProvider>
      <ClientTestContext value={context}>{content}</ClientTestContext>
    </PreferencesProvider>,
  );
}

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
