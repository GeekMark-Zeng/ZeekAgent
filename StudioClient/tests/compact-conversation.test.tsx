// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationTranscript } from "../src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../src/preferences";
import type { RecordValue } from "../src/state/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function toolMessage(id: string, type: string, callId: string, seconds = 0) {
  return {
    id,
    session_id: "session",
    turn_id: "turn",
    invocation_id: "main",
    role: type === "tool_call" ? "assistant" : "tool",
    status: "completed",
    created_at: new Date(Date.UTC(2026, 9, 12, 12, 0, seconds)).toISOString(),
    content_blocks: [
      {
        type,
        tool_call_id: callId,
        tool_name: "read_file",
        data:
          type === "tool_call"
            ? { path: "private-file.ts" }
            : { status: "succeeded" },
        text: type === "tool_result" ? "Detailed file output" : null,
      },
    ],
  };
}

function setup(messages: RecordValue[]) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {} });
  return render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ConversationTranscript
          messages={messages}
          invocations={[{ id: "main", kind: "main_agent", status: "running" }]}
          run={{ status: "running" }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("pairs a call with its result and hides tool details until the activity is expanded", () => {
  setup([
    toolMessage("call", "tool_call", "c1"),
    toolMessage("result", "tool_result", "c1", 1),
  ]);
  expect(screen.queryByText("private-file.ts")).toBeNull();
  expect(screen.queryByText("Detailed file output")).toBeNull();
  expect(screen.getAllByText("Read file")).toHaveLength(1);
  const group = screen.getByRole("button", {
    name: "Tool activity: Read file",
  });
  fireEvent.click(group);
  const call = screen.getByRole("button", { name: "Read file · Succeeded" });
  expect(call.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(call);
  expect(screen.getByText("Detailed file output")).toBeTruthy();
  expect(
    screen.queryAllByRole("button", { name: "Fork from message" }),
  ).toHaveLength(0);
});

it("shows failures in the collapsed group and keeps the error available on expansion", () => {
  const failure = toolMessage("result", "tool_result", "c1", 1);
  failure.status = "failed";
  failure.content_blocks[0].data = { status: "failed" };
  failure.content_blocks[0].text = "Permission was denied for this operation.";
  setup([toolMessage("call", "tool_call", "c1"), failure]);
  const group = screen.getByRole("button", {
    name: "Tool activity: Read file",
  });
  expect(group.textContent).toContain("Failed 1");
  expect(
    screen.queryByText("Permission was denied for this operation."),
  ).toBeNull();
  fireEvent.click(group);
  fireEvent.click(screen.getByRole("button", { name: "Read file · Failed" }));
  expect(
    screen.getByText("Permission was denied for this operation."),
  ).toBeTruthy();
});

it("keeps assistant text visible when the same response also calls tools", () => {
  const action = toolMessage("call", "tool_call", "c1");
  const messages: RecordValue[] = [
    {
      ...action,
      content_blocks: [
        { type: "text", text: "Checking the current file." },
        ...action.content_blocks,
      ],
    },
    toolMessage("result", "tool_result", "c1", 1),
    {
      id: "answer",
      role: "assistant",
      content_blocks: [
        { type: "text", text: "The entry point needs one change." },
      ],
    },
    {
      id: "question",
      role: "user",
      content_blocks: [{ type: "text", text: "Can you show the fix?" }],
    },
  ];
  setup(messages);
  expect(screen.getByText("Checking the current file.")).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Fork from message" }),
  ).toBeNull();
  expect(screen.getByText("The entry point needs one change.")).toBeTruthy();
  expect(screen.getByText("Can you show the fix?")).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "Tool activity: Read file" }),
  );
  expect(screen.getAllByText("Checking the current file.")).toHaveLength(1);
});

it("shows a returned command's nonzero exit in the collapsed activity failure count", () => {
  const request = toolMessage("call", "tool_call", "command");
  const result = toolMessage("result", "tool_result", "command", 1);
  request.content_blocks[0].tool_name = "run_validation";
  result.content_blocks[0].tool_name = "run_validation";
  result.content_blocks[0].data = { status: "succeeded" };
  result.content_blocks[0].text = JSON.stringify({
    status: "exited",
    exit_code: 1,
  });
  setup([request, result]);
  const group = screen.getByRole("button", {
    name: "Tool activity: Validate fixed snapshot",
  });
  expect(group.textContent).toContain("Failed 1");
  fireEvent.click(group);
  expect(
    screen.getByRole("button", { name: "Validate fixed snapshot · Failed" }),
  ).toBeTruthy();
});

it("merges nearby operations into a single row without exposing their arguments", () => {
  setup([
    toolMessage("a", "tool_call", "a", 0),
    toolMessage("a-result", "tool_result", "a", 1),
    toolMessage("b", "tool_call", "b", 10),
    toolMessage("b-result", "tool_result", "b", 11),
  ]);
  const group = screen.getByRole("button", {
    name: "Tool activity: Read file",
  });
  expect(within(group).getByText("2")).toBeTruthy();
  expect(screen.queryByText("private-file.ts")).toBeNull();
  fireEvent.click(group);
  expect(
    screen.getAllByRole("button", { name: "Read file · Succeeded" }),
  ).toHaveLength(2);
});

it("labels a result whose tool name is unavailable without inventing a request", () => {
  const result = toolMessage("result", "tool_result", "unknown");
  result.content_blocks[0].tool_name = "";
  setup([result]);
  fireEvent.click(
    screen.getByRole("button", { name: "Tool activity: Tool result" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Tool result · Succeeded" }),
  );
  expect(screen.getByText("Detailed file output")).toBeTruthy();
  expect(screen.queryByText("Tool call")).toBeNull();
  expect(
    screen.queryAllByRole("button", { name: "Fork from message" }),
  ).toHaveLength(0);
});

it("retains an earlier failure when a later attempt reuses the same tool call identifier", () => {
  const failed = toolMessage("failed-result", "tool_result", "reused", 1);
  failed.content_blocks[0].data = { status: "failed" };
  failed.content_blocks[0].text = "The first attempt failed.";
  const succeeded = toolMessage(
    "successful-result",
    "tool_result",
    "reused",
    3,
  );
  succeeded.content_blocks[0].text = "The retry succeeded.";
  setup([
    {
      ...toolMessage("first-call", "tool_call", "reused", 0),
      attempt_id: "first-attempt",
    },
    failed,
    {
      ...toolMessage("retry-call", "tool_call", "reused", 2),
      attempt_id: "retry-attempt",
    },
    succeeded,
  ]);
  const group = screen.getByRole("button", {
    name: "Tool activity: Read file",
  });
  expect(group.textContent).toContain("Failed 1");
  expect(within(group).getByText("2")).toBeTruthy();
  fireEvent.click(group);
  fireEvent.click(screen.getByRole("button", { name: "Read file · Failed" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Read file · Succeeded" }),
  );
  expect(screen.getByText("The first attempt failed.")).toBeTruthy();
  expect(screen.getByText("The retry succeeded.")).toBeTruthy();
});
