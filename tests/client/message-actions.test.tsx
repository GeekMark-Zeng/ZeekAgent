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
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

function mount(
  role = "user",
  blocks = [{ type: "text", text: "Build **a game**" }],
  status = "completed",
  language = "en",
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language }),
  );
  const context = clientContext({ connected: false });
  const openAction = vi.fn();
  const read = vi.spyOn(context.api, "read");
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={{ ...context, openAction }}>
        <MessageView
          message={{
            id: "m1",
            session_id: "s1",
            role,
            status,
            version: 3,
            created_at: "2026-10-13T01:23:00Z",
            content_blocks: blocks,
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { ...view, openAction, read };
}

it("formats message time and its full date using the selected interface language", () => {
  const language = Intl.DateTimeFormat().resolvedOptions().locale.startsWith("zh") ? "en" : "zh-CN";
  const { container } = mount("user", undefined, "completed", language);
  const time = container.querySelector("footer time")!;
  const date = new Date(time.getAttribute("datetime")!);
  expect(time.textContent).toBe(date.toLocaleTimeString(language, {
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  }));
  expect(time.getAttribute("data-tooltip")).toBe(date.toLocaleString(language));
});

it("keeps the sender, time and copy together below user messages without pin queries", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  const { container, read } = mount();
  const sender = screen.getByText("You");
  expect(sender.closest("button, a")).toBeNull();
  expect(screen.queryByLabelText("Pin message")).toBeNull();
  expect(screen.queryByLabelText("Fork from message")).toBeNull();
  const footer =
    container.querySelector(".message-content")?.nextElementSibling;
  expect(footer?.tagName).toBe("FOOTER");
  expect(footer?.contains(sender)).toBe(true);
  expect(footer?.querySelector("time")?.dateTime).toBe("2026-10-13T01:23:00Z");
  expect(footer?.querySelectorAll("button")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Copy message" }));
  await waitFor(() =>
    expect(writeText).toHaveBeenCalledWith("Build **a game**"),
  );
  expect(read).not.toHaveBeenCalled();
});

it("offers forking after a completed Agent reply with its exact message version", () => {
  const { container, openAction } = mount("assistant");
  const fork = screen.getByRole("button", { name: "Fork from message" });
  expect(
    container
      .querySelector(".message-content")
      ?.nextElementSibling?.contains(fork),
  ).toBe(true);
  fireEvent.click(fork);
  expect(openAction).toHaveBeenCalledWith({
    operation: "previewFork",
    options: { path: { session_id: "s1" } },
    initial: { message_id: "m1", expected_message_version: 3 },
  });
});

it.each(["streaming", "failed", "superseded"])(
  "does not offer a fork for a %s reply",
  (status) => {
    mount("assistant", undefined, status);
    expect(screen.queryByLabelText("Fork from message")).toBeNull();
  },
);

it("does not offer a fork on tool output", () => {
  mount("tool");
  expect(screen.queryByLabelText("Fork from message")).toBeNull();
});

it("does not offer a fork on commentary attached to a tool call", () => {
  mount("assistant", [
    { type: "text", text: "Reading the file." },
    { type: "tool_call", text: "read_file" },
  ]);
  expect(screen.queryByLabelText("Fork from message")).toBeNull();
});
