// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const path = "C:/Harbor yard";
it("opens a separate addressed draft from a directory session without replacing the general draft", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const session = "session_" + "a".repeat(32);
  const submissions: unknown[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown = { items: [] };
    if (op === "getHyperAgent") data = { database_epoch: "db", enabled: true };
    if (op === "listHyperAgents") data = { items: [
      { session_id: session, session_title: "Harbor invoices", workspace_id: "west", workspace_name: "West" },
    ] };
    if (op === "createHyperObjective") {
      submissions.push(options.body);
      data = { objective_id: "new-goal", input_id: "source" };
    }
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}><HyperAgentPage /></ClientTestContext></PreferencesProvider>);
  const editor = () => screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  await screen.findByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor(), { target: { value: "Keep my general draft" } });
  async function chooseSession() {
    fireEvent.click(screen.getByRole("button", { name: "Workspace directory" }));
    const row = await screen.findByRole("group", { name: "Harbor invoices" });
    fireEvent.click(within(row).getByRole("button", { name: "Start a new task in this session" }));
  }
  await chooseSession();
  expect(editor().value).toContain(session);
  expect((screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement).disabled).toBe(true);
  const message = editor().value + "Inspect new arrivals.";
  fireEvent.change(editor(), { target: { value: message } });
  fireEvent.click(screen.getByRole("button", { name: "Return to conversation" }));
  expect(editor().value).toBe("Keep my general draft");
  await chooseSession();
  expect(editor().value).toBe(message);
  expect(submissions).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await vi.waitFor(() => expect(submissions).toEqual([{
    database_epoch: "db", text: message, interpretation: "conversation",
    execution_settings: { permission_level: "workspace_full" },
  }]));
});

function open(
  receipts: object[],
  currentPath = path,
  directoryStatus?: string,
  availability = "available",
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const ctx = clientContext({
    objectiveSource: {
      databaseEpoch: "db",
      objectiveId: "goal",
      inputId: "source",
      revision: 1,
    },
    startSessionDraft: vi.fn(),
  });
  bridge.request.mockImplementation(async (op) => {
    const responses: Record<string, unknown> = {
      getHyperAgent: { enabled: true, database_epoch: "db" },
      getHyperObjective: {
        id: "goal",
        title: "Harbor",
        intent: "active",
        input_revision: 1,
        directory_status: directoryStatus,
      },
      listHyperObjectiveInputs: {
        items: [
          {
            id: "source",
            issuer_kind: "user",
            input_revision: 1,
            text: "Set up Harbor",
            delivery_state: "workspace_registration",
            workspace_registrations: receipts,
          },
        ],
      },
      getWorkspace: {
        id: "harbor",
        root_path: currentPath,
        archived: false,
        version: 4,
      },
      getWorkspaceAvailability: {
        workspace_id: "harbor",
        workspace_version: 4,
        root_path: currentPath,
        status: availability,
      },
    };
    return { status: 200, headers: {}, data: responses[op] ?? { items: [] } };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={ctx}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return ctx;
}

it.each([
  ["created", "Empty workspace created"],
  ["registered", "Workspace registered"],
  ["reused", "Using existing workspace"],
])(
  "opens a draft in the exact workspace for a %s receipt",
  async (outcome, title) => {
    const ctx = open([
      { root_path: path, status: "succeeded", workspace_id: "harbor", outcome },
    ]);
    const receipt = (await screen.findByText(title)).closest("article")!;
    expect(within(receipt).getByText("Set up Harbor")).toBeTruthy();
    expect(within(receipt).getByText(path)).toBeTruthy();
    expect(ctx.startSessionDraft).not.toHaveBeenCalled();
    fireEvent.click(
      within(receipt).getByRole("button", {
        name: "Start a conversation here",
      }),
    );
    await vi.waitFor(() =>
      expect(ctx.startSessionDraft).toHaveBeenCalledWith("harbor"),
    );
  },
);

it("keeps a historical receipt visible when its workspace has moved", async () => {
  const ctx = open(
    [
      {
        root_path: path,
        status: "succeeded",
        workspace_id: "harbor",
        outcome: "registered",
      },
    ],
    "C:/Moved",
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Start a conversation here" }),
  );
  expect(
    await screen.findByText(
      "This workspace is no longer available at this path.",
    ),
  ).toBeTruthy();
  expect(ctx.startSessionDraft).not.toHaveBeenCalled();
});

it("keeps a historical receipt in place if the host sees a different directory at the same path", async () => {
  const ctx = open(
    [
      {
        root_path: path,
        status: "succeeded",
        workspace_id: "harbor",
        outcome: "created",
      },
    ],
    path,
    undefined,
    "changed",
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Start a conversation here" }),
  );
  expect(
    await screen.findByText(
      "This workspace is no longer available at this path.",
    ),
  ).toBeTruthy();
  expect(ctx.startSessionDraft).not.toHaveBeenCalled();
});

it("shows the original rejected path and reason without offering a project action", async () => {
  open([
    {
      root_path: path,
      status: "failed",
      reason: "directory_missing",
      message: "The requested directory does not exist.",
    },
  ]);
  const turn = (
    await screen.findByText("Workspace registration failed")
  ).closest("article")!;
  expect(within(turn).getByText(path)).toBeTruthy();
  expect(
    within(turn).getByText("The requested directory does not exist."),
  ).toBeTruthy();
  expect(
    within(turn).queryByRole("button", { name: "Start a conversation here" }),
  ).toBeNull();
});

it("shows the actual host result in the inspector for a directory-only objective", async () => {
  const receipt = {
    root_path: path,
    status: "succeeded",
    outcome: "created",
    workspace_id: "harbor",
  };
  open([receipt], path, "created");
  const inspector = (
    await screen.findByRole("heading", { name: "Objective status" })
  ).closest("aside")!;
  expect(
    await within(inspector).findByText("Empty workspace created"),
  ).toBeTruthy();
  expect(within(inspector).queryByText("Awaiting coordination")).toBeNull();
});

it("gives the transcript the full width of a 650-pixel coordination panel and keeps status accessible", async () => {
  const measure = vi
    .spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockReturnValue(new DOMRect(0, 0, 650, 810));
  try {
    open([{ root_path: path, status: "queued", job_id: "job" }]);
    expect(
      await screen.findByText("Workspace registration queued"),
    ).toBeTruthy();
    const toggle = screen.getByRole("button", {
      name: "Open activity",
    });
    expect(
      screen.queryByRole("separator", { name: "Resize activity" }),
    ).toBeNull();
    screen.getByRole("textbox", { name: "Message HyperAgent" }).focus();
    fireEvent.click(toggle);
    const dialog = screen.getByRole("dialog", { name: "Activity" });
    fireEvent.click(within(dialog).getByText("Manage objective"));
    expect(await within(dialog).findByRole("heading", { name: "Objective status" })).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Close activity" }));
    expect(document.activeElement).toBe(toggle);
  } finally {
    measure.mockRestore();
  }
});
