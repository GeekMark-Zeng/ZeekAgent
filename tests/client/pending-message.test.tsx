// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { ReactNode } from "react";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
const stream = vi.hoisted(() => ({
  loaded: true,
  run: {},
  messages: [] as Record<string, unknown>[],
  invocations: [],
  approvals: [],
  questions: [],
  inputs: [],
  events: [],
  revision: 0,
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({ useRunStream: () => stream }));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
  stream.messages = [];
});

async function setup() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ selectedSessionId: "existing" });
  const session = { id: "existing", workspace_id: "workspace", version: 1 };
  context.api.set("getSession", { path: { session_id: "existing" } }, session);
  bridge.request.mockImplementation(async (operation: string) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkspaceAvailability"
        ? { status: "available" }
        : operation === "getSession"
          ? session
          : { items: [] },
  }));
  const content = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(content());
  fireEvent.change(await screen.findByRole("textbox", { name: "Message" }), {
    target: { value: "Show this immediately" },
  });
  await waitFor(() =>
    expect(
      (
        screen.getByRole("button", {
          name: "Send message",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false),
  );
  return { ...view, content };
}

it("displays an existing session's submitted message before acceptance and replaces it with canonical history", async () => {
  const view = await setup();
  let accept!: (value: unknown) => void;
  bridge.request.mockImplementation((operation: string) =>
    operation === "createTurn"
      ? new Promise((resolve) => {
          accept = resolve;
        })
      : Promise.resolve({ status: 200, headers: {}, data: { items: [] } }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(
    screen.getByText("Show this immediately", { selector: ".message p" }),
  ).toBeTruthy();
  expect(
    screen.getByRole("status", { name: "Submitting message" }),
  ).toBeTruthy();
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("");
  await act(async () =>
    accept({
      status: 202,
      headers: {},
      data: { run_id: "run", turn_id: "turn" },
    }),
  );
  expect(
    screen.getByText("Show this immediately", { selector: ".message p" }),
  ).toBeTruthy();
  stream.messages = [
    {
      id: "canonical",
      role: "user",
      turn_id: "turn",
      status: "completed",
      content_blocks: [{ type: "text", text: "Show this immediately" }],
    },
  ];
  view.rerender(view.content());
  expect(
    screen.getAllByText("Show this immediately", { selector: ".message p" }),
  ).toHaveLength(1);
  expect(
    screen.queryByRole("status", { name: "Submitting message" }),
  ).toBeNull();
});

it("keeps the draft and request identity after a timed out send without displaying false success", async () => {
  await setup();
  let reject!: (reason: unknown) => void;
  bridge.request.mockImplementation((operation: string) =>
    operation === "createTurn"
      ? new Promise((_, fail) => {
          reject = fail;
        })
      : Promise.resolve({
          status: 200,
          headers: {},
          data: { status: "available" },
        }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(
    screen.getByRole("status", { name: "Submitting message" }),
  ).toBeTruthy();
  const first = bridge.request.mock.calls.find(
    ([op]) => op === "createTurn",
  )![1];
  await act(async () =>
    reject(
      new ServiceError({
        code: "request_timeout",
        message: "Timed out",
        retryable: true,
        status: 408,
      }),
    ),
  );
  expect(
    screen.queryByRole("status", { name: "Submitting message" }),
  ).toBeNull();
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("Show this immediately");
  await waitFor(() =>
    expect(
      (
        screen.getByRole("button", {
          name: "Send message",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false),
  );
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  const attempts = bridge.request.mock.calls.filter(
    ([op]) => op === "createTurn",
  );
  expect(attempts).toHaveLength(2);
  expect(attempts[1][1].requestId).toBe(first.requestId);
  await act(async () => reject(new Error("Still unavailable")));
});
