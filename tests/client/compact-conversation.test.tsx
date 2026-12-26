// @vitest-environment jsdom
import type { ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { CompactConversationMessages } from "../../apps/studio/src/features/conversation/CompactConversationMessages";
import { MessageView } from "../../apps/studio/src/features/conversation/MessageView";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function message(
  id: string,
  blocks: RecordValue[],
  patch: RecordValue = {},
): RecordValue {
  return {
    id,
    session_id: "session",
    turn_id: "turn",
    invocation_id: "main",
    role: "assistant",
    status: "completed",
    content_blocks: blocks,
    created_at: "2026-10-28T00:00:00Z",
    ...patch,
  };
}

function call(id: string, name = "read_file") {
  return message(id, [
    {
      type: "tool_call",
      tool_call_id: id,
      tool_name: name,
      data: { path: "private-file.ts" },
    },
  ]);
}

function result(id: string, failed = false) {
  return message(
    `${id}-result`,
    [
      {
        type: "tool_result",
        tool_call_id: id,
        tool_name: "read_file",
        data: { status: failed ? "failed" : "succeeded" },
        text: `Output for ${id}`,
      },
    ],
    { role: "tool", status: failed ? "failed" : "completed" },
  );
}

function shell(children: ReactNode) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {} });
  return (
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>{children}</ClientTestContext>
    </PreferencesProvider>
  );
}

function transcript(messages: RecordValue[], status = "running") {
  return shell(
    <CompactConversationMessages
      messages={messages}
      activeTools={[]}
      run={{ id: "run", turn_id: "turn", status }}
      invocations={{ main: { id: "main", run_id: "run", status } }}
    />,
  );
}

it("shows a delegated workspace instruction with its coordinator attribution", () => {
  render(
    transcript([
      message("assigned", [{ type: "text", text: "Review the ledger." }], {
        role: "coordinator",
      }),
    ]),
  );
  const attribution = screen.getByText("HyperAgent");
  expect(attribution.closest("footer")).toBeTruthy();
  expect(attribution.closest("button")).toBeNull();
  expect(
    within(attribution.closest("article")!).getByText("Review the ledger."),
  ).toBeTruthy();
});

const assignedText = "Check export.md and schema.json.";
const commandText = "Review the export format.\nRecord the signed acceptance evidence.";
const forwarded = message("excerpt", [{ type: "text", text: assignedText, data: {
  kind: "coordination_source_excerpt", input_id: "original-input", revision: 1,
} }], { role: "user", source_ids: ["original-input"], version: 1, content_digest: "excerpt-digest" });
const command = message("command", [{ type: "text", text: commandText }], {
  role: "coordinator", agent_name: "HyperAgent", source_ids: ["original-input", "dispatch"],
  version: 1, content_digest: "command-digest",
});

it("shows the forwarded source once with a linked sender and opens the work order outside the transcript", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext({ selectedSessionId: "session" });
  bridge.request.mockResolvedValue(responseForSource("original-input"));
  render(<PreferencesProvider><ClientTestContext value={client}>
    <CompactConversationMessages messages={[forwarded, command,
      message("own", [{ type: "text", text: assignedText }], { role: "user" }),
      message("reply", [{ type: "text", text: "Found the fields." }])]} activeTools={[]} />
  </ClientTestContext></PreferencesProvider>);
  const [assigned, own, reply] = screen.getAllByRole("article");
  expect(within(assigned).getByText(assignedText)).toBeTruthy();
  expect(within(own).getByText(assignedText)).toBeTruthy();
  expect(within(reply).getByText("Found the fields.")).toBeTruthy();
  const sender = within(assigned).getByRole("button", { name: /HyperAgent.*Open original coordination request/ });
  expect(sender.textContent).toBe("HyperAgent");
  expect(sender.closest("footer")?.querySelector("time")).toBeTruthy();
  const author = within(own).getByText("You");
  expect(author.closest("footer")?.querySelector("time")).toBeTruthy();
  expect(author.closest("button, a")).toBeNull();
  expect(screen.queryByText("Review the export format.")).toBeNull();
  expect(screen.queryByText("Record the signed acceptance evidence.")).toBeNull();
  const details = within(assigned).getByRole("button", { name: "Assignment details" });
  details.focus();
  fireEvent.click(details);
  const dialog = screen.getByRole("dialog", { name: "Assignment details" });
  expect(dialog.closest("article")).toBeNull();
  expect(within(dialog).getByText("Review the export format.")).toBeTruthy();
  fireEvent.click(within(dialog).getByText("Original execution instructions"));
  expect(dialog.textContent).toContain("Record the signed acceptance evidence.");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(details);
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(sender);
  await waitFor(() => expect(client.navigate).toHaveBeenCalledWith("hyperagent", {
    objectiveId: "stock", inputId: "original-input", revision: 2, databaseEpoch: "db",
  }));
  expect(bridge.request.mock.calls[0].slice(0, 2)).toEqual(["getHyperInstructionSource", {
    path: { session_id: "session", message_id: "command" },
    query: { message_version: 1, message_digest: "command-digest" },
  }]);
});

function responseForSource(input: string) {
  return { status: 200, headers: {}, data: {
    database_epoch: "db", objective_id: "stock", input_id: input, input_revision: 2,
  } };
}

it("attaches the receipt to its own original when a dispatch forwards two revisions", () => {
  const other = message("second-excerpt", [{ type: "text", text: "Also check the currency.", data: {
    kind: "coordination_source_excerpt", input_id: "other-source",
  } }], { role: "user", source_ids: ["other-source"] });
  render(transcript([forwarded, other, command]));
  const bubbles = screen.getAllByRole("article");
  expect(bubbles).toHaveLength(2);
  expect(within(bubbles[0]).getByText(assignedText)).toBeTruthy();
  expect(within(bubbles[0]).getByRole("button", { name: "Assignment details" })).toBeTruthy();
  expect(within(bubbles[1]).getByText("Also check the currency.")).toBeTruthy();
  expect(within(bubbles[1]).queryByRole("button", { name: "Assignment details" })).toBeNull();
});

it("links native assignments by their original message without attributing the user's own words", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext({ selectedSessionId: "session" });
  const blocks = [{ type: "text", text: assignedText }];
  const issued = message("ticket", blocks, {
    role: "user", agent_name: "HyperAgent", invocation_id: null, attempt_id: null, version: 1,
    content_digest: "original-digest", source_ids: ["source"],
  });
  bridge.request.mockResolvedValue(responseForSource("source"));
  render(<PreferencesProvider><ClientTestContext value={client}>
    <CompactConversationMessages messages={[
      issued, { ...issued, id: "self", agent_name: null, source_ids: ["instruction_typed"] },
      { ...issued, id: "steer", source_ids: ["source", "input_steer"] },
    ]} activeTools={[]} />
  </ClientTestContext></PreferencesProvider>);
  const [assigned, personal, followup] = screen.getAllByRole("article");
  expect(within(personal).getByText("You")).toBeTruthy();
  expect(within(followup).getByText("You")).toBeTruthy();
  const sender = within(assigned).getByRole("button", { name: /HyperAgent.*Open original coordination request/ });
  expect(within(assigned).queryByRole("button", { name: "Assignment details" })).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(sender);
  await waitFor(() => expect(client.navigate).toHaveBeenCalledWith("hyperagent", {
    objectiveId: "stock", inputId: "source", revision: 2, databaseEpoch: "db",
  }));
  expect(bridge.request.mock.calls[0].slice(0, 2)).toEqual(["getHyperInstructionSource", {
    path: { session_id: "session", message_id: "ticket" }, query: { message_version: 1, message_digest: "original-digest" },
  }]);
});

it("links a forwarded excerpt on its own page and keeps a different turn's instruction separate", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext({ selectedSessionId: "session" });
  bridge.request.mockResolvedValue(responseForSource("original-input"));
  render(<PreferencesProvider><ClientTestContext value={client}>
    <CompactConversationMessages messages={[forwarded, { ...command, turn_id: "other" }]} activeTools={[]} />
  </ClientTestContext></PreferencesProvider>);
  const [excerpt, other] = screen.getAllByRole("article");
  expect(within(other).getByText("Review the export format.")).toBeTruthy();
  expect(within(excerpt).queryByRole("button", { name: "Assignment details" })).toBeNull();
  fireEvent.click(within(excerpt).getByRole("button", { name: /HyperAgent.*Open original coordination request/ }));
  await waitFor(() => expect(client.navigate).toHaveBeenCalledTimes(1));
  expect(bridge.request.mock.calls[0][1]).toEqual({
    path: { session_id: "session", message_id: "excerpt" },
    query: { message_version: 1, message_digest: "excerpt-digest" },
  });
});

it("opens the recorded objective input from its owning workspace instruction", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({ selectedSessionId: "session" });
  const digest = "sha256:" + "a".repeat(64);
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {
    database_epoch: "db", objective_id: "stock", input_id: "follow", input_revision: 2,
  } });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <MessageView message={message("issued", [{ type: "text", text: "Count stock." }], {
      role: "coordinator", agent_name: "HyperAgent", content_digest: digest, version: 3,
      source_ids: ["follow", "command"],
    })} />
  </ClientTestContext></PreferencesProvider>);
  expect(bridge.request).not.toHaveBeenCalled();
  const sender = screen.getByRole("button", { name: /HyperAgent.*Open original coordination request/ });
  expect(sender.closest("footer")?.querySelector("time")).toBeTruthy();
  fireEvent.click(sender);
  await waitFor(() => expect(context.navigate).toHaveBeenCalledWith("hyperagent", {
    databaseEpoch: "db", objectiveId: "stock", inputId: "follow", revision: 2,
  }));
  expect(bridge.request.mock.calls[0].slice(0, 2)).toEqual(["getHyperInstructionSource", {
    path: { session_id: "session", message_id: "issued" }, query: { message_version: 3, message_digest: digest },
  }]);
});

it("shows one tool directly and opens its details without an extra group", () => {
  render(transcript([call("a"), result("a")]));
  expect(screen.queryByText("Output for a")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Tool activity: Read file" }),
  );
  expect(screen.getByText("Output for a")).toBeTruthy();
  expect(screen.getByText(/private-file.ts/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Read file" })).toBeNull();
});

it("opens a failed native browser check on its reason and retains the original receipt", async () => {
  const reason = "Could not prepare browser verification files. Check space and access to the temporary directory.";
  const block = {
    type: "tool_result", tool_call_id: "browser", tool_name: "run_browser",
    data: { status: "error", native_tool_result: true },
    text: JSON.stringify({ status: "exited", exit_code: 1, browser_error: reason, process_id: "packing-browser" }),
  };
  const request = message("browser", [{
    type: "tool_call", tool_call_id: "browser", tool_name: "run_browser",
    data: { entry_path: "index.html", input_paths: ["index.html"] },
  }]);
  render(transcript([request, message("failed-check", [block], { role: "tool" })]));
  expect(screen.queryByText(reason)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Tool activity: Verify in browser" }));
  const note = screen.getByRole("note", { name: "Failure reason" });
  expect(within(note).getByText(reason)).toBeTruthy();
  expect(screen.queryByText("Tool call")).toBeNull();
  const disclosure = screen.getByText("Technical details").closest("details")!;
  expect(disclosure.open).toBe(false);
  expect(disclosure.textContent).not.toContain("packing-browser");
  fireEvent.click(disclosure.querySelector("summary")!);
  expect(disclosure.open).toBe(true);
  await waitFor(() => expect(disclosure.textContent).toContain("packing-browser"));
  expect(disclosure.textContent).toContain("index.html");
  expect(within(disclosure).getByText("Tool call")).toBeTruthy();
});

it("updates a single group title from thinking to the currently running tool", () => {
  const thought = message(
    "thought",
    [
      {
        block_id: "reason",
        type: "reasoning",
        text: "Inspect the actual inputs.",
      },
    ],
    { status: "streaming" },
  );
  const { rerender } = render(transcript([thought]));
  const first = screen.getByRole("button", { name: "Thinking..." });
  expect(first.textContent).toBe("Thinking...");
  expect(first.querySelector(".activity-loading")).toBeTruthy();
  expect(first.querySelector(".activity-indicator")).toBeNull();
  rerender(transcript([{ ...thought, status: "completed" }, call("a")]));
  const group = screen.getByRole("button", {
    name: "Tool activity: Read file",
  });
  expect(group).toBe(first);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(group.querySelector(".activity-loading")).toBeTruthy();
  expect(group.querySelector(".activity-indicator")).toBeNull();
  expect(screen.queryByText("Inspect the actual inputs.")).toBeNull();
  fireEvent.click(group);
  expect(screen.getAllByRole("button").map((row) => row.textContent)).toEqual([
    "Read file",
    "Thinking",
    "Read file",
  ]);
});

it("freezes the first three tool names at a reply and abbreviates further tools", () => {
  render(
    transcript([
      call("a"),
      result("a"),
      call("b", "edit_file"),
      result("b"),
      call("c", "run_shell"),
      result("c"),
      call("d", "search_content"),
      result("d"),
      message("answer", [
        { type: "text", text: "The change is ready for review." },
      ]),
    ]),
  );
  const group = screen.getByRole("button", {
    name: "Tool activity: Read file, Edit file, Run shell, ...",
  });
  expect(group.textContent).toBe("Read file, Edit file, Run shell, ...");
  expect(group.querySelector(".activity-loading")).toBeNull();
  expect(screen.getByText("The change is ready for review.")).toBeTruthy();
  fireEvent.click(group);
  expect(screen.getByRole("button", { name: "Search content" })).toBeTruthy();
  expect(within(group.closest("section")!).getAllByRole("button")).toHaveLength(
    5,
  );
});

it("returns thinking to a static label once the recorded thought ends", () => {
  const thought = message(
    "thought",
    [{ type: "reasoning", block_id: "reason" }],
    {
      status: "streaming",
    },
  );
  const view = render(transcript([thought]));
  expect(screen.getByRole("button", { name: "Thinking..." }).textContent).toBe(
    "Thinking...",
  );
  view.rerender(transcript([{ ...thought, status: "completed" }], "succeeded"));
  const ended = screen.getByRole("button", { name: "Thinking" });
  expect(ended.textContent).toBe("Thinking");
  expect(ended.querySelector(".activity-loading")).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
});

it("uses as many tool names as recorded and preserves repeated calls in their order", () => {
  render(
    transcript([
      call("a"),
      result("a"),
      call("b"),
      result("b"),
      message("answer", [{ type: "text", text: "Read both files." }]),
    ]),
  );
  expect(
    screen.getByRole("button", { name: "Tool activity: Read file, Read file" })
      .textContent,
  ).toBe("Read file, Read file");
});

it("keeps failure badges out of the conversation without changing the recorded result", () => {
  render(transcript([call("a"), result("a", true)]));
  const row = screen.getByRole("button", { name: "Tool activity: Read file" });
  expect(row.textContent).toBe("Read file");
  expect(screen.queryByText(/Failed/)).toBeNull();
  expect(row.querySelector(".activity-loading")).toBeNull();
  fireEvent.click(row);
  expect(screen.getByText("Output for a")).toBeTruthy();
  expect(
    screen.getByText(
      (_, element) =>
        element?.tagName === "CODE" &&
        !!element.textContent?.includes('"status": "failed"'),
    ),
  ).toBeTruthy();
  expect(screen.queryByText("failed")).toBeNull();
});

it("retains separate attempts with a reused call ID and their original outputs", () => {
  render(
    transcript([
      call("a"),
      result("a", true),
      { ...call("a"), id: "retry" },
      {
        ...result("a"),
        id: "retry-result",
        content_blocks: [
          {
            type: "tool_result",
            tool_call_id: "a",
            tool_name: "read_file",
            text: "Retry output",
          },
        ],
      },
      message("answer", [
        { type: "text", text: "Both attempts remain recorded." },
      ]),
    ]),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Tool activity: Read file, Read file" }),
  );
  for (const button of screen.getAllByRole("button", { name: "Read file" }))
    fireEvent.click(button);
  expect(screen.getByText("Output for a")).toBeTruthy();
  expect(screen.getByText("Retry output")).toBeTruthy();
});

it("retains an orphan result without inventing a tool request", () => {
  const orphan = result("a");
  (orphan.content_blocks as RecordValue[])[0].tool_name = "";
  render(transcript([orphan]));
  fireEvent.click(
    screen.getByRole("button", { name: "Tool activity: Tool result" }),
  );
  expect(screen.getByText("Output for a")).toBeTruthy();
  expect(screen.queryByText("Tool call")).toBeNull();
});

it("starts a new group after an answer instead of reopening the previous one", () => {
  render(
    transcript([
      call("a"),
      result("a"),
      message("answer", [{ type: "text", text: "First checkpoint reached." }]),
      call("b", "write_file"),
    ]),
  );
  const first = screen.getByRole("button", {
    name: "Tool activity: Read file",
  });
  const second = screen.getByRole("button", {
    name: "Tool activity: Write file",
  });
  expect(first.querySelector(".activity-loading")).toBeNull();
  expect(second.querySelector(".activity-loading")).toBeTruthy();
  expect(
    first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("does not render a download button for malformed tool metadata with no artifact ID", () => {
  render(
    shell(
      <MessageView
        message={message("invalid", [
          {
            type: "artifact",
            artifact_id: null,
            data: {
              type: "invalid_tool_call",
              name: "run_browser",
              error: "Invalid JSON",
            },
          },
        ])}
      />,
    ),
  );
  expect(screen.queryByRole("button")).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
});

it("retains access to genuine attached artifacts", () => {
  render(
    shell(
      <MessageView
        message={message("attached", [
          { type: "artifact", artifact_id: "artifact-valid" },
        ])}
      />,
    ),
  );
  expect(screen.getByRole("button", { name: "artifact-valid" })).toBeTruthy();
});
