// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); vi.resetAllMocks(); });
const ok = (data: unknown) => ({ status: 200, headers: {}, data });
const message = "Connection to the background service was interrupted. Reconnecting may restore updates.";
const interrupted = () => new ServiceError({ code: "connection_failed", message, retryable: true });

function start(read: () => Promise<unknown>, chinese = false) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: chinese ? "zh-CN" : "en" }));
  const client = clientContext();
  bridge.request.mockImplementation((op) => op === "getHyperAgent" ? read() : Promise.resolve(ok({ items: [] })));
  render(<PreferencesProvider><ClientTestContext value={client}><HyperAgentPage /></ClientTestContext></PreferencesProvider>);
  return client;
}

it("keeps the draft mounted and retries a single interrupted authority read without reconnecting", async () => {
  const state = ok({ enabled: true, database_epoch: "original" });
  let resume!: (value: unknown) => void;
  const read = vi.fn().mockResolvedValueOnce(state).mockRejectedValueOnce(interrupted())
    .mockImplementationOnce(() => new Promise(resolve => { resume = resolve; }));
  const client = start(read);
  const draft = await screen.findByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "Unsent release question" } });
  act(() => client.api.refresh("getHyperAgent"));
  await waitFor(() => expect(read).toHaveBeenCalledTimes(3));
  expect(draft.isConnected).toBe(true);
  expect(screen.getByRole("alert").textContent).toMatch(/last confirmed/i);
  expect(draft.matches(":disabled")).toBe(true);
  await act(async () => resume(state));
  expect(screen.getByRole("textbox", { name: "Message HyperAgent" })).toBe(draft);
  expect(draft.value).toBe("Unsent release question");
  expect(draft.matches(":disabled")).toBe(false);
  expect(client.connect).not.toHaveBeenCalled();
});

it("localizes a persistent interruption, keeps retries bounded and allows an explicit retry", async () => {
  const read = vi.fn().mockRejectedValueOnce(interrupted()).mockRejectedValueOnce(interrupted())
    .mockResolvedValueOnce(ok({ database_epoch: "db", enabled: true }));
  const client = start(read, true);
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).not.toContain(message);
  expect(alert.textContent).toContain("\u4e0e\u540e\u53f0\u670d\u52a1");
  fireEvent.click(screen.getByRole("button", { name: "\u91cd\u8bd5" }));
  expect(await screen.findByRole("textbox")).toBeTruthy();
  expect(read).toHaveBeenCalledTimes(3);
  expect(client.connect).not.toHaveBeenCalled();
});

it("discards a late retry after the active service connection changes", async () => {
  const old = ok({ enabled: true, database_epoch: "old" });
  const current = ok({ enabled: true, database_epoch: "new" });
  let finish!: (value: unknown) => void;
  const read = vi.fn().mockResolvedValueOnce(old).mockRejectedValueOnce(interrupted())
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; })).mockResolvedValueOnce(current);
  const client = start(read);
  const draft = await screen.findByRole("textbox") as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "Only in the old database" } });
  act(() => client.api.refresh("getHyperAgent"));
  await screen.findByRole("alert");
  act(() => client.api.clear());
  await waitFor(() => expect(read).toHaveBeenCalledTimes(4));
  await act(async () => finish(old));
  expect(client.api.snapshot(client.api.key("getHyperAgent")).data).toEqual(current.data);
  expect(draft.isConnected).toBe(false);
  expect((await screen.findByRole("textbox") as HTMLTextAreaElement).value).toBe("");
});

it("never restores cached authority after access is denied, including on a later interruption", async () => {
  const denied = new ServiceError({ code: "permission_denied", message: "Access denied.", retryable: false, status: 403 });
  const read = vi.fn().mockResolvedValueOnce(ok({ enabled: true, database_epoch: "db" }))
    .mockRejectedValueOnce(denied).mockRejectedValueOnce(interrupted()).mockRejectedValueOnce(interrupted());
  const client = start(read);
  await screen.findByRole("textbox");
  act(() => client.api.refresh("getHyperAgent"));
  await screen.findByText("Access denied.");
  expect(read).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(read).toHaveBeenCalledTimes(4));
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("suspends an open dispatch dialog and restores its unsaved settings after authority is confirmed", async () => {
  const state = ok({ enabled: true, database_epoch: "db", max_active_work_items: 4, config_revision: 2 });
  const read = vi.fn().mockResolvedValueOnce(state).mockRejectedValueOnce(interrupted())
    .mockRejectedValueOnce(interrupted()).mockResolvedValueOnce(state);
  const client = start(read);
  fireEvent.click(await screen.findByRole("button", { name: "Dispatch settings" }));
  const field = screen.getByRole("textbox", { name: "Maximum active work items" });
  fireEvent.change(field, { target: { value: "6" } });
  act(() => client.api.refresh("getHyperAgent"));
  await waitFor(() => expect(read).toHaveBeenCalledTimes(3));
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  const restored = await screen.findByRole("textbox", { name: "Maximum active work items" }) as HTMLInputElement;
  expect(restored.value).toBe("6");
  expect(bridge.request.mock.calls.some(([op]) => op === "updateHyperAgent")).toBe(false);
});
