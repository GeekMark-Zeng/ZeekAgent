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
import App from "../../apps/studio/src/App";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientProvider } from "../../apps/studio/src/state/ClientProvider";
import { useClient } from "../../apps/studio/src/state/client-context";
import { request } from "../../packages/desktop-bridge/channel-client";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../apps/studio/src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <div>Session</div>,
}));
vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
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

    version: 2,
    archived: false,
  };
  context.api.set(
    "listSessions",
    { query: {} },
    {
      items: [
        session,
        { ...session, id: "s2", title: "Old task", archived: true },
      ],
    },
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

it("places HyperAgent first in the main navigation", () => {
  sidebar();
  const navigation = within(screen.getByRole("navigation", { name: "Main navigation" }));
  expect(navigation.getAllByRole("button")[0]).toBe(navigation.getByRole("button", { name: "HyperAgent" }));
});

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

function resizeHandle() {
  const handle = screen.getByRole("separator", { name: "Resize sidebar" });
  handle.setPointerCapture = vi.fn();
  handle.releasePointerCapture = vi.fn();
  class Pointer extends MouseEvent {
    readonly pointerId = 1;
  }
  vi.stubGlobal("PointerEvent", Pointer);
  return handle;
}

it("collapses a widened sidebar before there is too little space for the docked inspector", () => {
  localStorage.setItem("zeek-studio-explorer-width", "480");
  sidebar();
  const toggle = screen.getByRole("button", {
    name: "Toggle session explorer",
  });
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  act(() => {
    window.innerWidth = 1300;
    window.dispatchEvent(new Event("resize"));
  });
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  act(() => {
    window.innerWidth = 1440;
    window.dispatchEvent(new Event("resize"));
  });
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  expect(resizeHandle().getAttribute("aria-valuenow")).toBe("480");
});

it("finishes a width drag when it triggers automatic collapse without reopening the sidebar", () => {
  vi.stubGlobal("innerWidth", 1200);
  sidebar();
  const handle = resizeHandle();
  fireEvent.pointerDown(handle, { button: 0, clientX: 277 });
  fireEvent.pointerMove(handle, { clientX: 407 });
  expect(
    screen
      .getByRole("button", { name: "Toggle session explorer" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  expect(document.body.classList.contains("resizing-explorer")).toBe(false);
  fireEvent.click(
    screen.getByRole("button", { name: "Toggle session explorer" }),
  );
  expect(resizeHandle().getAttribute("aria-valuenow")).toBe("350");
  expect(localStorage.getItem("zeek-studio-explorer-width")).toBe("350");
});

it("drags the sidebar edge, remembers its width and resets on double-click", () => {
  sidebar();
  const handle = resizeHandle();
  expect(handle.getAttribute("aria-valuenow")).toBe("220");
  fireEvent.pointerDown(handle, { button: 0, clientX: 284 });
  fireEvent.pointerMove(handle, { clientX: 404 });
  fireEvent.pointerUp(handle);
  expect(handle.getAttribute("aria-valuenow")).toBe("340");
  cleanup();
  sidebar();
  const restored = screen.getByRole("separator", { name: "Resize sidebar" });
  expect(restored.getAttribute("aria-valuenow")).toBe("340");
  fireEvent.doubleClick(restored);
  expect(restored.getAttribute("aria-valuenow")).toBe("220");
});

it("supports bounded keyboard resizing and retains the width across responsive collapse", () => {
  sidebar();
  const handle = resizeHandle();
  fireEvent.keyDown(handle, { key: "End" });
  fireEvent.keyDown(handle, { key: "ArrowRight" });
  expect(handle.getAttribute("aria-valuenow")).toBe("480");
  act(() => {
    window.innerWidth = 1050;
    window.dispatchEvent(new Event("resize"));
  });
  expect(
    screen.queryByRole("separator", { name: "Resize sidebar" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Toggle session explorer" }),
  );
  expect(handle.getAttribute("aria-valuenow")).toBe("480");
  fireEvent.keyDown(handle, { key: "Home" });
  fireEvent.keyDown(handle, { key: "ArrowLeft" });
  expect(handle.getAttribute("aria-valuenow")).toBe("220");
});

it("cancels interrupted resizing without saving the partial width", () => {
  sidebar();
  const handle = resizeHandle();
  fireEvent.pointerDown(handle, { button: 0, clientX: 284 });
  fireEvent.pointerMove(handle, { clientX: 384 });
  expect(handle.getAttribute("aria-valuenow")).toBe("320");
  fireEvent.pointerCancel(handle);
  expect(handle.getAttribute("aria-valuenow")).toBe("220");
  expect(document.body.classList.contains("resizing-explorer")).toBe(false);
  cleanup();
  sidebar();
  expect(
    screen
      .getByRole("separator", { name: "Resize sidebar" })
      .getAttribute("aria-valuenow"),
  ).toBe("220");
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

it("keeps the sidebar focused on active sessions without archive or cleanup navigation", () => {
  sidebar();
  expect(screen.getByRole("group", { name: "Fix login" })).toBeTruthy();
  expect(screen.queryByRole("group", { name: "Old task" })).toBeNull();
  expect(screen.queryByRole("tablist", { name: "Session list" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Session cleanup" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Archived and deleted workspaces" }),
  ).toBeNull();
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
