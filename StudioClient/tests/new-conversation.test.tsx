// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RequestOptions } from "../src/bridge/channel-client";
import type { OperationId } from "../src/contracts/operation-types";
import type { ReactNode } from "react";
const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
vi.mock("../src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
vi.mock("../src/state/use-run-stream", () => ({
  useRunStream: () => ({
    loaded: false,
    run: {},
    messages: [],
    invocations: [],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    revision: 0,
  }),
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const session = {
  id: "created-session",
  title: "Fix the build",
  mode: "build",
  model_ref: null,
  execution_mode: "trusted_local",
  workspace_id: "workspace",
  version: 1,
};
const response = (data: unknown) => ({ status: 200, headers: {}, data });

function setup(
  override?: (
    operation: OperationId,
    options: RequestOptions,
  ) => Promise<unknown> | undefined,
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    selectedSessionId: "",
    workspaceId: "workspace",
  });
  bridge.request.mockImplementation(async (operation, options) => {
    const overridden = override?.(operation, options);
    if (overridden) return overridden;
    if (operation === "createSession" || operation === "getSession")
      return response(session);
    if (operation === "createTurn")
      return response({ run_id: "first-run", turn_id: "first-turn" });
    if (operation === "getRun")
      return response({ id: "first-run", status: "running" });
    return response({ items: [] });
  });
  function Harness() {
    const [id, setId] = useState("");
    const [draft, setDraft] = useState(() => crypto.randomUUID());
    return (
      <PreferencesProvider>
        <ClientTestContext
          value={{
            ...context,
            selectedSessionId: id,
            selectSession: (value) => {
              context.selectSession(value);
              setId(value);
            },
          }}
        >
          <button
            onClick={() => {
              setId("");
              setDraft(crypto.randomUUID());
            }}
          >
            Blank conversation
          </button>
          <output>{id || "blank"}</output>
          <button onClick={() => setId("")}>Return to blank</button>
          <ConversationPage draftKey={draft} />
        </ClientTestContext>
      </PreferencesProvider>
    );
  }
  render(<Harness />);
  return context;
}
const calls = (operation: string) =>
  bridge.request.mock.calls.filter(([name]) => name === operation);
const typeMessage = () =>
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Fix the build" },
  });

it("creates a titled session only on first send and starts its first turn", async () => {
  const context = setup();
  expect(calls("createSession")).toHaveLength(0);
  expect(screen.getByRole("textbox", { name: "Message" })).toBe(
    document.activeElement,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createTurn")).toHaveLength(1));
  expect(calls("createSession")[0][1].body).toEqual({
    workspace_id: "workspace",
    execution_mode: "trusted_local",
    title: "Fix the build",
    model_ref: null,
  });
  expect(calls("createTurn")[0][1]).toMatchObject({
    path: { session_id: session.id },
    body: {
      input: { content_blocks: [{ type: "text", text: "Fix the build" }] },
      mode: "build",
      busy_action: "reject",
    },
  });
  await waitFor(() =>
    expect(
      (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
        .value,
    ).toBe(""),
  );
  expect(context.selectSession).toHaveBeenCalledExactlyOnceWith(session.id);
  await waitFor(() =>
    expect(
      calls("getRun").some(
        ([, options]) => options.path.run_id === "first-run",
      ),
    ).toBe(true),
  );
});

it("keeps the message after first-turn failure and retries in the same session with the same identity", async () => {
  let attempts = 0;
  const context = setup((operation) =>
    operation === "createTurn" && attempts++ === 0
      ? Promise.reject(new Error("Temporary send failure"))
      : undefined,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Temporary send failure"),
  );
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("Fix the build");
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createTurn")).toHaveLength(2));
  expect(calls("createSession")).toHaveLength(1);
  expect(calls("createTurn")[1][1]).toEqual(calls("createTurn")[0][1]);
  await waitFor(() =>
    expect(
      (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
        .value,
    ).toBe(""),
  );
});

it("reuses the creation identity after an unconfirmed response", async () => {
  let attempts = 0;
  const context = setup((operation) =>
    operation === "createSession" && attempts++ === 0
      ? Promise.reject(new Error("Connection interrupted"))
      : undefined,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Connection interrupted"),
  );
  expect(calls("createTurn")).toHaveLength(0);
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .readOnly,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createTurn")).toHaveLength(1));
  expect(calls("createSession")[1][1]).toEqual(calls("createSession")[0][1]);
});

it("prevents duplicate submissions and keeps a newer blank conversation selected", async () => {
  let finish!: (value: unknown) => void;
  const context = setup((operation) =>
    operation === "createSession"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : undefined,
  );
  typeMessage();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(calls("createSession")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Blank conversation" }));
  await act(async () => finish(response(session)));
  await waitFor(() => expect(calls("createTurn")).toHaveLength(1));
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(screen.getByRole("status").textContent).toBe("blank");
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("");
});

it("edits draft model and execution preferences without creating or patching a session", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.click(screen.getByRole("option", { name: "Plan" }));
  fireEvent.click(screen.getByRole("button", { name: "Execution mode" }));
  fireEvent.click(screen.getByRole("option", { name: "Isolated" }));
  expect(calls("createSession")).toHaveLength(0);
  expect(calls("patchSession")).toHaveLength(0);
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createSession")).toHaveLength(1));
  expect(calls("createSession")[0][1].body).toMatchObject({
    mode: "plan",
    execution_mode: "isolated",
  });
});

it("starts with editable blank input when leaving a previously promoted draft session", async () => {
  setup();
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createTurn")).toHaveLength(1));
  await waitFor(() =>
    expect(
      (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
        .value,
    ).toBe(""),
  );
  fireEvent.click(screen.getByRole("button", { name: "Return to blank" }));
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  expect(input.readOnly).toBe(false);
  expect(input.value).toBe("");
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createSession")).toHaveLength(2));
});

it("uploads attachments without creating a session and includes them in the first turn", async () => {
  setup();
  bridge.uploadFile.mockResolvedValue(
    response({
      id: "image-1",
      filename: "design.png",
      media_type: "image/png",
    }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Attach text or images" }),
  );
  await waitFor(() => expect(screen.getByText("design.png")).toBeTruthy());
  expect(bridge.uploadFile).toHaveBeenCalledWith("message", undefined);
  expect(calls("createSession")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createTurn")).toHaveLength(1));
  expect(calls("createSession")[0][1].body.title).toBe("design.png");
  expect(calls("createTurn")[0][1].body.input).toMatchObject({
    content_blocks: [{ type: "image", artifact_id: "image-1", detail: "auto" }],
    attachments: ["image-1"],
  });
});
