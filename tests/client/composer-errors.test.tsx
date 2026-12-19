// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  request: vi.fn(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkspaceAvailability" ? { status: "available" } : {},
  })),
  uploadFile: vi.fn(),
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

it("keeps email and code samples as plain text in a Sim request", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const sendRequest = vi.spyOn(context.api, "mutate").mockRejectedValueOnce(
    new ServiceError({ status: 422, code: "invalid_request", retryable: false, message: "Rejected" }),
  );
  render(<PreferencesProvider><ClientTestContext value={context}>
    <Composer session={{workspace_id:"ws"}} draftKey={crypto.randomUUID()} run={{}} onRun={vi.fn()} />
  </ClientTestContext></PreferencesProvider>);
  const text = "Explain `@reviewer` and user@example.com";
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "/sim " + text } });
  const send = screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement;
  await waitFor(() => expect(send.disabled).toBe(false));
  fireEvent.click(send);
  await screen.findByRole("alert");
  expect(sendRequest.mock.calls[0][1]?.body).toMatchObject({
    harness_mode: "sim", input: { content_blocks: [{type: "text", text}], mentioned_agents: [] },
  });
});

it("retains the selected mode after rejection and consumes it only on the new task receipt", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const create = vi.spyOn(context.api, "mutate").mockRejectedValueOnce(
    new ServiceError({ status:422, code:"invalid_request", retryable:false,
      message:"Choose another model." }),
  );
  const started = { session: { id: "harness" }, run: { run_id: "initial", harness_selection_applied: true } };
  create.mockResolvedValueOnce({ status:201, headers:{}, data: started });
  vi.spyOn(context.api, "acceptSessionStart").mockReturnValue(started.session);
  const onRun = vi.fn();
  render(<PreferencesProvider><ClientTestContext value={context}>
    <Composer session={{workspace_id:"ws"}} draftKey={crypto.randomUUID()} run={{}} onRun={onRun} />
  </ClientTestContext></PreferencesProvider>);
  const input = screen.getByRole("textbox", {name:"Message"});
  const picker = screen.getByRole("button", {name:"New task mode"});
  const send = screen.getByRole("button", {name:"Send message"}) as HTMLButtonElement;
  fireEvent.change(input, { target:{ value:"/sim  Read this." } });
  await waitFor(() => expect(send.disabled).toBe(false));
  fireEvent.click(send);
  await screen.findByRole("alert");
  expect(picker.textContent).toContain("Sim");
  fireEvent.change(input, { target:{ value:" Read this." } });
  fireEvent.click(send);
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("initial"));
  for (const [,options] of create.mock.calls) {
    if (!options) throw new Error("Expected a task request with an explicit draft mode.");
    expect(options.body).toMatchObject({ harness_mode:"sim", input:{ content_blocks:[{type:"text",text:" Read this."}] } });
  }
  expect(create).toHaveBeenCalledTimes(2);
  expect(picker.textContent).toContain("Standard mode");
});

it("retains a rejected first-message error beside the preserved editable draft", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const create = vi.spyOn(context.api, "mutate").mockRejectedValueOnce(
    new ServiceError({
      status: 503,
      code: "dependency_unavailable",
      retryable: false,
      message: "Choose a model before starting the session.",
      details: { service: { configuration_required: "model_ref" } },
    }),
  );
  const accepted = {
    session: { id: "new-session" },
    run: { run_id: "new-run" },
  };
  create.mockResolvedValueOnce({ status: 201, headers: {}, data: accepted });
  vi.spyOn(context.api, "acceptSessionStart").mockReturnValue(accepted.session);
  const onRun = vi.fn();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Composer
          session={{ workspace_id: "ws" }}
          draftKey={crypto.randomUUID()}
          run={{}}
          onRun={onRun}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  fireEvent.change(input, { target: { value: "Build the scoped game." } });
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
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(
    "Choose a model before starting the session.",
  );
  expect(alert.textContent).toContain("Choose a model in the composer");
  expect(input.value).toBe("Build the scoped game.");
  expect(input.readOnly).toBe(false);
  expect(create).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("new-run"));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(create).toHaveBeenCalledTimes(2);
});

it("offers settings for a missing provider credential while preserving the draft", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  vi.spyOn(context.api, "mutate").mockRejectedValueOnce(
    new ServiceError({
      status: 503,
      code: "credential_unavailable",
      retryable: false,
      message: "The saved credential is missing.",
      details: { service: { configuration_required: "credential_ref" } },
    }),
  );
  const onRun = vi.fn();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Composer
          session={{ workspace_id: "ws" }}
          draftKey={crypto.randomUUID()}
          run={{}}
          onRun={onRun}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  fireEvent.change(input, {
    target: { value: "Create a new game in its own directory." },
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
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  const settings = await screen.findByRole("button", { name: "Open settings" });
  expect(screen.getByRole("alert").textContent).toContain("Providers & models");
  expect(input.value).toBe("Create a new game in its own directory.");
  expect(input.readOnly).toBe(false);
  expect(onRun).not.toHaveBeenCalled();
  fireEvent.click(settings);
  expect(context.navigate).toHaveBeenCalledWith("settings");
});
