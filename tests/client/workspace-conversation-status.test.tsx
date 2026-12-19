// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { request, chooseDirectory } from "../../packages/desktop-bridge/channel-client";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { CurrentWorkspace } from "../../apps/studio/src/features/workspaces/CurrentWorkspace";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../../packages/design-system/i18n";
import { ServiceError } from "../../packages/client-sdk/protocol";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  request: vi.fn(),
  chooseDirectory: vi.fn(),
}));
const workspace = {
  id: "w1",
  name: "Project",
  version: 2,
  root_path: "C:/Projects/Project",
};
const session = { id: "s1", workspace_id: "w1" };
const t = (value: string) => translate(value, "zh-CN");
beforeEach(() => {
  vi.mocked(request).mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkspaceAvailability"
        ? { ...workspace, workspace_id: "w1", status: "missing" }
        : operation === "getWorkspace"
          ? workspace
          : { items: [] },
  }));
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  localStorage.clear();
});

it("keeps the draft readable and blocks sending when the session directory is missing", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <Composer session={session} run={{}} onRun={vi.fn()} />
    </ClientTestContext>,
  );
  const input = screen.getByRole("textbox", { name: t("Message") });
  fireEvent.change(input, { target: { value: "Continue the work" } });
  await screen.findByText(t("Directory not found"));
  expect(
    (
      screen.getByRole("button", {
        name: t("Send message"),
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.keyDown(input, { key: "Enter" });
  expect((input as HTMLTextAreaElement).value).toBe("Continue the work");
  expect(
    vi
      .mocked(request)
      .mock.calls.some(([operation]) => operation === "createTurn"),
  ).toBe(false);
});

it("marks the actual conversation workspace even when the sidebar filters another workspace", async () => {
  const context = clientContext({ workspaceId: "another" });
  context.api.set("getSession", { path: { session_id: "s1" } }, session);
  render(
    <ClientTestContext value={context}>
      <CurrentWorkspace workspaces={[workspace]} />
    </ClientTestContext>,
  );
  expect(await screen.findByText(t("Directory not found"))).toBeTruthy();
  expect(screen.getByText("Project")).toBeTruthy();
});

it("reenables sending after a successful recheck without discarding the draft", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <Composer session={session} run={{}} onRun={vi.fn()} />
    </ClientTestContext>,
  );
  const input = screen.getByRole("textbox", { name: t("Message") });
  fireEvent.change(input, {
    target: { value: "Retry after restoring the folder" },
  });
  await screen.findByText(t("Directory not found"));
  vi.mocked(request).mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkspaceAvailability"
        ? { workspace_id: "w1", status: "available" }
        : workspace,
  }));
  fireEvent.click(screen.getByRole("button", { name: t("Check again") }));
  await waitFor(() =>
    expect(
      (
        screen.getByRole("button", {
          name: t("Send message"),
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false),
  );
  expect((input as HTMLTextAreaElement).value).toBe(
    "Retry after restoring the folder",
  );
});

it("requires explicit confirmation and sends the reviewed workspace version when reassociating", async () => {
  const context = clientContext();
  vi.mocked(chooseDirectory).mockResolvedValue("D:/Moved/Project");
  render(
    <ClientTestContext value={context}>
      <Composer session={session} run={{}} onRun={vi.fn()} />
    </ClientTestContext>,
  );
  await screen.findByText(t("Directory not found"));
  fireEvent.click(screen.getByRole("button", { name: t("Relink directory") }));
  fireEvent.click(
    await screen.findByRole("button", { name: t("Browse folders") }),
  );
  await waitFor(() =>
    expect(
      (
        screen.getByRole("textbox", {
          name: t("New directory"),
        }) as HTMLInputElement
      ).value,
    ).toBe("D:/Moved/Project"),
  );
  expect(
    vi.mocked(request).mock.calls.some(([op]) => op === "reassociateWorkspace"),
  ).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: t("Confirm directory") }));
  await waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      "reassociateWorkspace",
      expect.objectContaining({
        path: { workspace_id: "w1" },
        headers: { "If-Match": '"2"' },
        body: { root_path: "D:/Moved/Project" },
      }),
    ),
  );
});

it("refreshes a conflicting directory version for review without silently retrying", async () => {
  let version = 2;
  vi.mocked(request).mockImplementation(async (operation) => {
    if (operation === "reassociateWorkspace") {
      version = 3;
      throw new ServiceError({
        code: "version_conflict",
        status: 412,
        retryable: false,
        message: "The workspace version changed.",
      });
    }
    return {
      status: 200,
      headers: {},
      data:
        operation === "getWorkspaceAvailability"
          ? { status: "missing" }
          : operation === "getWorkspace"
            ? {
                ...workspace,
                version,
                root_path:
                  version === 2 ? workspace.root_path : "D:/Updated/Project",
              }
            : { items: [] },
    };
  });
  render(
    <ClientTestContext value={clientContext()}>
      <Composer session={session} run={{}} onRun={vi.fn()} />
    </ClientTestContext>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: t("Relink directory") }),
  );
  const input = await screen.findByRole("textbox", {
    name: t("New directory"),
  });
  fireEvent.change(input, { target: { value: "D:/Selected/Project" } });
  const confirm = screen.getByRole("button", { name: t("Confirm directory") });
  await waitFor(() =>
    expect((confirm as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(confirm);
  expect(await screen.findByText("D:/Updated/Project")).toBeTruthy();
  expect(
    vi
      .mocked(request)
      .mock.calls.filter(([op]) => op === "reassociateWorkspace"),
  ).toHaveLength(1);
  fireEvent.click(confirm);
  await waitFor(() =>
    expect(
      vi
        .mocked(request)
        .mock.calls.filter(([op]) => op === "reassociateWorkspace")[1]?.[1]
        ?.headers,
    ).toEqual({ "If-Match": '"3"' }),
  );
});
