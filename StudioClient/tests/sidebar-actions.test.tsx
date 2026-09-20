// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { PreferencesProvider } from "../src/preferences";
import { ClientProvider } from "../src/state/ClientProvider";
import { useClient } from "../src/state/client-context";
import { request } from "../src/bridge/channel-client";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <div>Conversation</div>,
}));
vi.mock("../src/bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  desktopAvailable: () => false,
  request: vi.fn(),
}));
beforeEach(() => {
  vi.stubGlobal("innerWidth", 1440);
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("lets the user dismiss a notification and continue editing", () => {
  function Content() {
    const { notice } = useClient();
    return (
      <>
        <input aria-label="Message" />
        <button onClick={() => notice("Select a model.")}>Notify</button>
      </>
    );
  }
  render(
    <PreferencesProvider>
      <ClientProvider>
        <Content />
      </ClientProvider>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Notify" }));
  expect(screen.getByRole("status").textContent).toContain("Select a model.");
  fireEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));
  expect(screen.queryByRole("status")).toBeNull();
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "Edited" },
  });
  expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe(
    "Edited",
  );
});

function sidebar() {
  const context = clientContext();
  const session = {
    id: "s1",
    title: "Fix login",
    mode: "build",
    version: 2,
    archived: false,
  };
  context.api.set(
    "listSessions",
    { query: { archived: false } },
    { items: [session] },
  );
  context.api.set(
    "listSessions",
    { query: { archived: true } },
    { items: [{ ...session, id: "s2", title: "Old task", archived: true }] },
  );
  vi.spyOn(context.api, "read").mockImplementation(
    async (op, options) =>
      context.api.snapshot(context.api.key(op, options)).data,
  );
  vi.mocked(request).mockResolvedValue({
    status: 200,
    headers: { etag: '"7"' },
    data: { ...session, version: 7 },
  });
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 200,
    headers: {},
    data: { ...session, version: 8, archived: true },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutate };
}

it("collapses the explorer first and opens it as an overlay without shrinking the conversation", () => {
  sidebar();
  const toggle = screen.getByRole("button", {
    name: "Toggle session explorer",
  });
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  act(() => {
    window.innerWidth = 1050;
    window.dispatchEvent(new Event("resize"));
  });
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByRole("group", { name: "Fix login" })).toBeNull();
  fireEvent.click(toggle);
  expect(screen.getByRole("group", { name: "Fix login" })).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Close session explorer" }),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "Close session explorer" }),
  );
  act(() => {
    window.innerWidth = 1440;
    window.dispatchEvent(new Event("resize"));
  });
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getByRole("group", { name: "Fix login" })).toBeTruthy();
});

it("archives one session using its fresh version without selecting it", async () => {
  const { context, mutate } = sidebar();
  fireEvent.click(
    within(screen.getByRole("group", { name: "Fix login" })).getByRole(
      "button",
      { name: "Archive session" },
    ),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith("patchSession", {
      path: { session_id: "s1" },
      headers: { "If-Match": '"7"' },
      body: { archived: true },
    }),
  );
  expect(context.selectSession).not.toHaveBeenCalledWith("s1");
  await waitFor(() =>
    expect(screen.queryByRole("group", { name: "Fix login" })).toBeNull(),
  );
});

it("restores an archived session from its own row", async () => {
  const { mutate } = sidebar();
  mutate.mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: "s2", title: "Old task", archived: false },
  });
  fireEvent.click(screen.getByRole("tab", { name: "Archived" }));
  fireEvent.click(
    within(screen.getByRole("group", { name: "Old task" })).getByRole(
      "button",
      { name: "Restore session" },
    ),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        path: { session_id: "s2" },
        body: { archived: false },
      }),
    ),
  );
});

it("keeps a session visible and reports an archive conflict", async () => {
  const { context, mutate } = sidebar();
  mutate.mockRejectedValue(
    new Error("The session changed. Refresh and try again."),
  );
  fireEvent.click(
    within(screen.getByRole("group", { name: "Fix login" })).getByRole(
      "button",
      { name: "Archive session" },
    ),
  );
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith(
      "The session changed. Refresh and try again.",
    ),
  );
  expect(screen.getByRole("group", { name: "Fix login" })).toBeTruthy();
  expect(context.selectSession).not.toHaveBeenCalled();
});
