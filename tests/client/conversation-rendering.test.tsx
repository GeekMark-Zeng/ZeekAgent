// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MessageView } from "../../apps/studio/src/features/conversation/MessageView";
import { MarkdownMessage } from "../../apps/studio/src/MarkdownMessage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../../packages/client-core/records";
import { ToolCallCard } from "../../apps/studio/src/features/conversation/ToolCallCard";
import { translate } from "../../packages/design-system/i18n";
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
function show(message: RecordValue) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  return render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({ connected: false })}>
        <MessageView message={message} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}
it("omits reasoning text while retaining the public answer", () => {
  const { container } = show({
    id: "m",
    role: "assistant",
    status: "completed",
    content_blocks: [
      { type: "reasoning", text: "Internal working notes" },
      { type: "text", text: "The public answer" },
    ],
  });
  expect(container.textContent).not.toContain("Internal working notes");
  expect(screen.getByText("The public answer")).toBeTruthy();
});
it("surfaces tool failure text without requiring raw JSON expansion", () => {
  show({
    id: "tool",
    role: "tool",
    status: "completed",
    content_blocks: [
      {
        type: "tool_result",
        tool_name: "run_shell",
        text: "Native shell exceeds the current tool or filesystem ceiling.",
        data: { status: "error", operation_id: null },
      },
    ],
  });
  expect(
    screen.getByText(
      "Native shell exceeds the current tool or filesystem ceiling.",
    ),
  ).toBeTruthy();
  expect(screen.getByText("Failed")).toBeTruthy();
});
it("keeps expensive tool arguments collapsed until requested", () => {
  show({
    id: "tool",
    role: "assistant",
    status: "streaming",
    content_blocks: [
      {
        type: "tool_call",
        tool_name: "read_file",
        text: '{"path":"sample.py"}',
      },
    ],
  });
  expect(screen.queryByLabelText("Copy code")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Read file/ }));
  expect(screen.getByRole("button", { name: "Copy code" })).toBeTruthy();
});
it("shows a running tool until its execution ends", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const block = {
    type: "tool_call",
    tool_name: "run_shell",
    data: { command: "npm test" },
  };
  const view = (running: boolean) => (
    <PreferencesProvider>
      <ToolCallCard block={block} streaming={false} running={running} />
    </PreferencesProvider>
  );
  const { rerender } = render(view(true));
  expect(
    screen.getByRole("button", { name: "Run shell · Running" }),
  ).toBeTruthy();
  rerender(view(false));
  expect(screen.queryByText("Running")).toBeNull();
});

it("shows the localized native browser error on the workspace result card", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  const reason = "Could not prepare the isolated browser verification page.";
  const block = {
    type: "tool_result", tool_name: "run_browser", data: { status: "error", native_tool_result: true },
    text: JSON.stringify({ status: "exited", exit_code: 1, browser_error: reason }),
  };
  render(<PreferencesProvider><ToolCallCard block={block} streaming={false} /></PreferencesProvider>);
  const translated = translate(reason, "zh-CN");
  expect(screen.getByText(translated)).toBeTruthy();
  expect(translated).not.toBe(reason);
});
it("retains a code block's copy state as more streamed prose arrives", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn(async () => {}) },
  });
  const content = "```javascript\nconsole.log('hello');\n```";
  const { rerender } = render(
    <PreferencesProvider>
      <MarkdownMessage text={content} streaming />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy(),
  );
  rerender(
    <PreferencesProvider>
      <MarkdownMessage text={`${content}\n\nMore explanation`} streaming />
    </PreferencesProvider>,
  );
  expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
});

it("animates tool argument preparation before a dispatch event exists", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ToolCallCard
        block={{ type: "tool_call", tool_name: "read_file" }}
        streaming
      />
    </PreferencesProvider>,
  );
  expect(
    screen
      .getByRole("button", { name: "Read file \u00b7 Preparing" })
      .querySelector(".activity-loading"),
  ).toBeTruthy();
});
