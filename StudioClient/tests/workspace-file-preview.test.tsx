// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../src/bridge/channel-client";
import { WorkspaceFilePreview } from "../src/features/workspaces/WorkspaceFilePreview";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../src/bridge/channel-client", async (load) => ({
  ...(await load<typeof import("../src/bridge/channel-client")>()),
  request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("drops an outstanding file read when the current workspace changes", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  let finish!: () => void;
  let oldSignal: AbortSignal | undefined;
  vi.mocked(request).mockImplementation(async (_op, options = {}) => {
    if (options.query?.path === ".")
      return {
        data: {
          kind: "directory",
          path: ".",
          entries: [
            { path: options.path!.workspace_id + ".html", kind: "file" },
          ],
        },
      } as never;
    oldSignal = options.signal;
    await new Promise<void>((resolve) => {
      finish = resolve;
    });
    return {
      data: { path: "first.html", kind: "text", text: "old workspace content" },
    } as never;
  });
  const context = clientContext({ connected: true });
  const content = (id: string) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <WorkspaceFilePreview workspaceId={id} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(content("first"));
  fireEvent.click(await screen.findByRole("button", { name: "first.html" }));
  view.rerender(content("second"));
  expect(
    await screen.findByRole("button", { name: "second.html" }),
  ).toBeTruthy();
  await act(async () => finish());
  expect(oldSignal?.aborted).toBe(true);
  expect(screen.queryByText("old workspace content")).toBeNull();
  expect(screen.queryByRole("button", { name: "first.html" })).toBeNull();
});
