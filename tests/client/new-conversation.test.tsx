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
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RequestOptions } from "../../packages/desktop-bridge/channel-client";
import type { OperationId } from "../../packages/client-sdk/generated/operation-types";
import type { ReactNode } from "react";
import { ServiceError } from "../../packages/client-sdk/protocol";
const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({
    panels,
    toolbar,
  }: {
    panels: { conversation: ReactNode };
    toolbar: ReactNode;
  }) => (
    <>
      {toolbar}
      {panels.conversation}
    </>
  ),
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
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

  model_ref: null,
  execution_mode: "trusted_local",
  workspace_id: "workspace",
  version: 1,
};
const started = {
  title_job_id: "title-job",
  session: { ...session, title: "Fix the build" },
  run: {
    run_id: "first-run",
    turn_id: "first-turn",
    status: "queued",
    generation: 1,
    version: 1,
  },
  title_usage: {
    input_tokens: null,
    output_tokens: null,
    total_tokens: null,
    estimated: false,
    source: "unavailable",
  },
};
const response = (data: unknown) => ({ status: 200, headers: {}, data });

async function setup(
  override?: (
    operation: OperationId,
    options: RequestOptions,
  ) => Promise<unknown> | undefined,
  initialWorkspace = "workspace",
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    selectedSessionId: "",
    workspaceId: initialWorkspace,
  });
  bridge.request.mockImplementation(async (operation, options) => {
    const overridden = override?.(operation, options);
    if (overridden) return overridden;
    if (operation === "createSessionFromMessage") return response(started);
    if (operation === "getWorkspaceAvailability")
      return response({ workspace_id: "workspace", status: "available" });
    if (operation === "getServiceSettings") return response({ version: 1 });
    if (operation === "getWorkspaceConfiguration")
      return response({ effective: {} });
    if (operation === "listWorkspaces")
      return response({
        items: [
          {
            id: "workspace",
            name: "ZeekTest",
            version: 1,
            root_path: "C:/ZeekTest",
          },
        ],
      });
    if (operation === "getSession") return response(started.session);
    if (operation === "createTurn")
      return response({ run_id: "first-run", turn_id: "first-turn" });
    if (operation === "getRun")
      return response({ id: "first-run", status: "running" });
    return response({ items: [] });
  });
  function Harness() {
    const [id, setId] = useState("");
    const [workspaceId, setWorkspaceId] = useState(initialWorkspace);
    const [draft, setDraft] = useState(() => crypto.randomUUID());
    return (
      <PreferencesProvider>
        <ClientTestContext
          value={{
            ...context,
            selectedSessionId: id,
            workspaceId,
            selectWorkspace: (value) => {
              context.selectWorkspace(value);
              setWorkspaceId(value);
            },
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
          <button onClick={() => setWorkspaceId("")}>
            Show all workspaces
          </button>
          <ConversationPage draftKey={draft} />
        </ClientTestContext>
      </PreferencesProvider>
    );
  }
  await act(async () => {
    render(<Harness />);
  });
  return context;
}
const calls = (operation: string) =>
  bridge.request.mock.calls.filter(([name]) => name === operation);
const typeMessage = () =>
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Fix the build" },
  });

it("preserves selected draft permissions and the composer when choosing its first workspace", async () => {
  const context = await setup(undefined, "");
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  fireEvent.click(screen.getByRole("button", { name: "Session permissions" }));
  fireEvent.click(await screen.findByRole("option", { name: /Full access/ }));
  fireEvent.click(input);
  const choice = await screen.findByRole("option", { name: /ZeekTest/ });
  await waitFor(() =>
    expect((choice as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(choice);
  await waitFor(() => expect(input.readOnly).toBe(false));
  expect(screen.getByRole("textbox", { name: "Message" })).toBe(input);
  expect(context.selectWorkspace).toHaveBeenCalledWith("workspace");
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(calls("createSessionFromMessage")).toHaveLength(1),
  );
  expect(calls("createSessionFromMessage")[0][1].body).toMatchObject({
    workspace_id: "workspace",
    permission_level: "full",
    input: { content_blocks: [{ type: "text", text: "Fix the build" }] },
  });
});

it("clears the draft workspace when the sidebar returns to all workspaces", async () => {
  await setup(undefined, "");
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  fireEvent.click(input);
  const choice = await screen.findByRole("option", { name: /ZeekTest/ });
  await waitFor(() =>
    expect((choice as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(choice);
  await waitFor(() => expect(input.readOnly).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Show all workspaces" }));
  const current = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  expect(current.readOnly).toBe(true);
  expect(current.placeholder).toBe("Select a workspace to start…");
  fireEvent.click(current);
  const nextChoice = await screen.findByRole("option", { name: /ZeekTest/ });
  await waitFor(() =>
    expect((nextChoice as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(nextChoice);
  await waitFor(() => expect(current.readOnly).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Show all workspaces" }));
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .readOnly,
  ).toBe(true);
  expect(calls("createSessionFromMessage")).toHaveLength(0);
});

it("shows the first message and animated submission state while session admission is pending", async () => {
  let finish!: (value: unknown) => void;
  await setup((operation) =>
    operation === "createSessionFromMessage"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : undefined,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  const pending = await screen.findByRole("status", {
    name: "Submitting first message",
  });
  expect(pending.textContent).toContain(
    "Waiting for the background service to accept the message",
  );
  expect(
    document.querySelector(".pending-first-message .markdown-body")
      ?.textContent,
  ).toContain("Fix the build");
  expect(pending.querySelector(".activity-loading")).not.toBeNull();
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("");
  expect(
    (
      screen.getByRole("button", {
        name: "Execution environment",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  expect(screen.queryByRole("button", { name: "Agent mode" })).toBeNull();
  await act(async () => finish(response(started)));
  await waitFor(() =>
    expect(
      screen.queryByRole("status", { name: "Submitting first message" }),
    ).toBeNull(),
  );
});

it("requires an explicit new conversation after its original creation was deleted", async () => {
  await setup((operation) =>
    operation === "createSessionFromMessage"
      ? Promise.reject(
          new ServiceError({
            code: "resource_not_found",
            status: 410,
            retryable: false,
            message: "The original session was deleted.",
          }),
        )
      : undefined,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(
    await screen.findByText(
      "This session was deleted. Choose New session to start again.",
    ),
  ).toBeTruthy();
  expect(
    (screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .readOnly,
  ).toBe(false);
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Message" }), {
    key: "Enter",
  });
  expect(calls("createSessionFromMessage")).toHaveLength(1);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Blank conversation" }));
  });
  typeMessage();
  expect(
    (screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement)
      .disabled,
  ).toBe(false);
});

it("blocks new turns in archived workspaces while keeping the draft editable", async () => {
  await setup((operation) =>
    operation === "getWorkspace"
      ? Promise.resolve(response({ id: "workspace", archived: true }))
      : undefined,
  );
  typeMessage();
  expect(
    await screen.findByText(
      "Restore the archived workspace or session before starting a new turn.",
    ),
  ).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Message" }), {
    key: "Enter",
  });
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .readOnly,
  ).toBe(false);
});

it("creates a titled session only on first send and starts its first turn", async () => {
  const context = await setup();
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  expect(screen.getByRole("textbox", { name: "Message" })).toBe(
    document.activeElement,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("getRun").length).toBeGreaterThan(0));
  expect(calls("createSessionFromMessage")).toHaveLength(1);
  expect(calls("createSessionFromMessage")[0][1].body).toEqual({
    workspace_id: "workspace",
    execution_mode: "trusted_local",
    model_ref: null,
    reasoning_effort: null,
    permission_level: "workspace_full",
    input: {
      content_blocks: [{ type: "text", text: "Fix the build" }],
      attachments: [],
      mentioned_agents: [],
    },
  });
  expect(calls("createTurn")).toHaveLength(0);
  expect(
    context.api.snapshot(
      context.api.key("getSession", { path: { session_id: session.id } }),
    ).data,
  ).toMatchObject({ title: "Fix the build" });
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

it("keeps the draft and does not select a session when title generation fails", async () => {
  const context = await setup((operation) =>
    operation === "createSessionFromMessage"
      ? Promise.reject(
          new Error(
            "Title generation failed; no session or first run was created.",
          ),
        )
      : undefined,
  );
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith(
      "Title generation failed; no session or first run was created.",
    ),
  );
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(calls("createTurn")).toHaveLength(0);
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("Fix the build");
});

it("reuses the creation identity after an unconfirmed response", async () => {
  let attempts = 0;
  const context = await setup((operation) =>
    operation === "createSessionFromMessage" && attempts++ === 0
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
  expect(
    (
      screen.getByRole("button", {
        name: "Execution environment",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("getRun").length).toBeGreaterThan(0));
  expect(calls("createSessionFromMessage")[1][1]).toEqual(
    calls("createSessionFromMessage")[0][1],
  );
});

it("prevents duplicate submissions and keeps a newer blank conversation selected", async () => {
  let finish!: (value: unknown) => void;
  const context = await setup((operation) =>
    operation === "createSessionFromMessage"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : undefined,
  );
  typeMessage();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(calls("createSessionFromMessage")).toHaveLength(1);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Blank conversation" }));
  });
  await act(async () => finish(response(started)));
  expect(calls("createTurn")).toHaveLength(0);
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(screen.getByRole("status").textContent).toBe("blank");
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("");
});

it("selects the execution backend before creating a session", async () => {
  await setup();
  expect(screen.queryByRole("button", { name: "Session settings" })).toBeNull();
  const execution = screen.getByRole("button", {
    name: "Execution environment",
  });
  expect(execution.closest(".session-runtime-controls")).toBeTruthy();
  expect(execution.closest(".composer")).toBeNull();
  fireEvent.click(execution);
  fireEvent.click(screen.getByRole("option", { name: "Isolated" }));
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  expect(calls("patchSession")).toHaveLength(0);
  typeMessage();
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
  await waitFor(() =>
    expect(calls("createSessionFromMessage")).toHaveLength(1),
  );
  expect(calls("createSessionFromMessage")[0][1].body).toMatchObject({
    execution_mode: "isolated",
  });
  await waitFor(() =>
    expect(
      (
        screen.getByRole("button", {
          name: "Execution environment",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true),
  );
});

it("starts with editable blank input when leaving a previously promoted draft session", async () => {
  await setup();
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("getRun").length).toBeGreaterThan(0));
  await waitFor(() =>
    expect(
      (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
        .value,
    ).toBe(""),
  );
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Return to blank" }));
  });
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  expect(input.readOnly).toBe(false);
  expect(input.value).toBe("");
  typeMessage();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(calls("createSessionFromMessage")).toHaveLength(2),
  );
});

it("uploads attachments without creating a session and includes them in the first turn", async () => {
  await setup();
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
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("getRun").length).toBeGreaterThan(0));
  expect(calls("createSessionFromMessage")[0][1].body).not.toHaveProperty(
    "title",
  );
  expect(calls("createTurn")).toHaveLength(0);
  expect(calls("createSessionFromMessage")[0][1].body.input).toMatchObject({
    content_blocks: [{ type: "image", artifact_id: "image-1", detail: "auto" }],
    attachments: ["image-1"],
  });
});

it("does not create a conversation to execute a session-only slash command", async () => {
  const context = await setup();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "/plan" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith(
      "Send your first message before using session commands.",
    ),
  );
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  expect(context.openAction).not.toHaveBeenCalled();
});

it.each(["model_ref", "credential_ref"])(
  "updates rejected first-message feedback after a model change (%s)",
  async (requiredConfiguration) => {
    let attempts = 0;
    const failure =
      requiredConfiguration === "model_ref"
        ? "No main model is configured."
        : "The credential is unavailable.";
    const context = await setup((operation) => {
      if (operation === "createSessionFromMessage" && attempts++ === 0)
        return Promise.reject(
          new ServiceError({
            code:
              requiredConfiguration === "model_ref"
                ? "dependency_unavailable"
                : "credential_unavailable",
            status: 503,
            retryable: false,
            message: failure,
            details: {
              service: { configuration_required: requiredConfiguration },
              headers: {},
            },
          }),
        );
      if (operation === "listProviders")
        return Promise.resolve(
          response({
            items: [
              {
                id: "provider",
                enabled: true,
                definition: {
                  name: "Provider",
                  model_profiles: [
                    {
                      name: "chat-model",
                      reasoning: true,
                      reasoning_effort_levels: ["low", "high"],
                    },
                  ],
                },
              },
            ],
          }),
        );
      return undefined;
    });
    bridge.uploadFile.mockResolvedValue(
      response({
        id: "notes",
        filename: "notes.txt",
        media_type: "text/plain",
      }),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Attach text or images" }),
    );
    await waitFor(() => expect(screen.getByText("notes.txt")).toBeTruthy());
    typeMessage();
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await waitFor(() => expect(context.notice).toHaveBeenCalledWith(failure));
    const input = screen.getByRole("textbox", {
      name: "Message",
    }) as HTMLTextAreaElement;
    expect(input.readOnly).toBe(false);
    expect(input.value).toBe("Fix the build");
    expect(screen.getByText("notes.txt")).toBeTruthy();
    for (const name of [
      "Session model",
      "Attach text or images",
      "Remove attachment",
    ])
      expect(
        (screen.getByRole("button", { name }) as HTMLButtonElement).disabled,
      ).toBe(false);
    fireEvent.change(input, { target: { value: "Fix the corrected task" } });
    fireEvent.click(screen.getByRole("button", { name: "Session model" }));
    fireEvent.click(screen.getByRole("option", { name: "chat-model" }));
    await waitFor(() => {
      if (requiredConfiguration === "model_ref") {
        expect(screen.queryByText(failure)).toBeNull();
      } else {
        expect(screen.getByText(failure)).toBeTruthy();
      }
    });
    expect(calls("createSessionFromMessage")).toHaveLength(1);
    expect(input.value).toBe("Fix the corrected task");
    expect(screen.getByText("notes.txt")).toBeTruthy();
    expect(screen.getByRole("listbox", { name: "Session model" })).toBeTruthy();
    fireEvent.change(screen.getByRole("slider", { name: "Reasoning effort" }), {
      target: { value: "2" },
    });
    fireEvent.pointerUp(
      screen.getByRole("slider", { name: "Reasoning effort" }),
    );
    fireEvent.keyDown(
      screen.getByRole("slider", { name: "Reasoning effort" }),
      {
        key: "Escape",
      },
    );
    expect(
      (
        screen.getByRole("button", {
          name: "Execution environment",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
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
    await waitFor(() =>
      expect(calls("createSessionFromMessage")).toHaveLength(2),
    );
    const [first, corrected] = calls("createSessionFromMessage");
    expect(corrected[1].requestId).not.toBe(first[1].requestId);
    expect(corrected[1].body).toMatchObject({
      model_ref: "provider/chat-model",
      reasoning_effort: "high",

      input: {
        content_blocks: [{ type: "text", text: "Fix the corrected task" }],
        attachments: ["notes"],
      },
    });
  },
);

it.each([
  { status: 503, code: "dependency_unavailable" },
  { status: 503, code: "credential_unavailable" },
  { status: 408, code: "request_timeout" },
  { status: 409, code: "idempotency_conflict" },
])(
  "keeps the original request for an uncertain $status / $code result",
  async ({ status, code }) => {
    let attempts = 0;
    const context = await setup((operation) =>
      operation === "createSessionFromMessage" && attempts++ === 0
        ? Promise.reject(
            new ServiceError({
              status,
              code,
              message: "Result not confirmed",
              retryable: true,
            }),
          )
        : undefined,
    );
    typeMessage();
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await waitFor(() =>
      expect(context.notice).toHaveBeenCalledWith("Result not confirmed"),
    );
    expect(
      (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
        .readOnly,
    ).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await waitFor(() =>
      expect(calls("createSessionFromMessage")).toHaveLength(2),
    );
    expect(calls("createSessionFromMessage")[1][1]).toEqual(
      calls("createSessionFromMessage")[0][1],
    );
  },
);

it("sends the original workspace Markdown once from the preview", async () => {
  await setup();
  const source = "## Import\n\n| file | status |\n|---|---|\n| one.csv | **ready** |\n\n- [ ] Check duplicates";
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), { target: { value: source } });
  fireEvent.click(screen.getByRole("button", { name: "Preview Markdown" }));
  const preview = screen.getByRole("region", { name: "Markdown preview" });
  expect(preview.querySelector("table strong")?.textContent).toBe("ready");
  expect(preview.querySelector("input[type=checkbox]:disabled")).toBeTruthy();
  expect(calls("createSessionFromMessage")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(calls("createSessionFromMessage")).toHaveLength(1));
  expect(calls("createSessionFromMessage")[0][1].body.input.content_blocks).toEqual([{ type: "text", text: source }]);
  await waitFor(() => expect(screen.queryByRole("region", { name: "Markdown preview" })).toBeNull());
});
