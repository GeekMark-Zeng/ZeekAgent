// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceTargets } from "../../apps/studio/src/features/hyperagent/WorkspaceTargets";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

it.each([false, true])("keeps an unfinished answer out of a new plan after its question changes (retry %s)", async (
  loseResponse,
) => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  let version = 1;
  let submissions = 0;
  bridge.request.mockImplementation(async (operation) => {
    let data: unknown = {};
    if (operation === "getHyperAgent") data = { database_epoch: "epoch", enabled: true };
    if (operation === "listHyperObjectives") data = { items: [{ id: "o", title: "Review invoices" }] };
    if (operation === "getHyperObjective") {
      data = { id: "o", version: 5, intent: "active", input_revision: 1, planning: { status: "proposed" } };
    }
    if (operation === "listHyperObjectiveInputs") {
      data = { items: [{ id: "input", text: "Review", input_revision: 1 }] };
    }
    if (operation === "listHyperTargetResolutions") {
      const candidate = {
        id: "ledger",
        name: "project",
        root_path: "/project-" + version,
        aliases: [version === 1 ? "Main ledger" : "Revised ledger"],
      };
      data = {
        items: [{
          id: "question",
          version,
          source_input_id: "input",
          input_revision: 1,
          outcome: "Check invoices",
          state: "needs_choice",
          candidates: [candidate],
        }],
      };
    }
    if (operation === "submitHyperObjectiveInput") {
      if (++submissions === 1 && loseResponse) throw Error("Response lost after accepting instruction");
      data = { objective_id: "o", input_id: "next" };
    }
    return { status: 200, headers: {}, data };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: "Review invoices" }));
  await screen.findByText("/project-1");
  const editor = screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  fireEvent.change(editor, { target: { value: "I mean Mai" } });
  version = 2;
  act(() => context.api.refresh("listHyperTargetResolutions", { objective_id: "o" }));
  await screen.findByText("/project-2");
  const answer = "I mean Main ledger";
  fireEvent.change(editor, { target: { value: answer } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect((await screen.findByRole("alert")).textContent).toContain("workspace choices changed");
  expect(submissions).toBe(0);
  expect(editor.value).toBe(answer);
  expect(bridge.request.mock.calls.some(([op]) => op === "answerHyperTargetResolution")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Send as a new instruction" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitHyperObjectiveInput",
      expect.objectContaining({ body: expect.objectContaining({ text: answer, database_epoch: "epoch" }) }),
    ),
  );
  if (loseResponse) {
    await screen.findByText("Response lost after accepting instruction");
    version = 3;
    act(() => context.api.refresh("listHyperTargetResolutions", { objective_id: "o" }));
    await screen.findByText("/project-3");
    fireEvent.click(screen.getByRole("button", { name: "Retry submission" }));
  }
  await waitFor(() => expect(editor.value).toBe(""));
  const attempts = bridge.request.mock.calls.filter(([op]) => op === "submitHyperObjectiveInput");
  expect(attempts).toHaveLength(loseResponse ? 2 : 1);
  if (loseResponse) expect(attempts[1]).toEqual(attempts[0]);
  expect(bridge.request.mock.calls.some(([op]) => op === "answerHyperTargetResolution")).toBe(false);
});

it("translates the workspace question and receipt while preserving the supplied outcome and path", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  render(
    <PreferencesProvider>
      <WorkspaceTargets
        enabled
        choose={() => {}}
        rows={[
          {
            id: "question",
            outcome: "Review ledger",
            state: "needs_choice",
            candidates: [{ id: "w", name: "Ledger", root_path: "/lab/Ledger" }],
          },
          {
            id: "receipt",
            outcome: "Open",
            state: "registered",
            workspace: { root_path: "/main/Ledger" },
            answer_text: "2",
          },
        ]}
      />
    </PreferencesProvider>,
  );
  expect(
    screen.getByText(
      "\u8fd9\u9879\u5de5\u4f5c\u7531\u54ea\u4e2a\u5de5\u4f5c\u533a\u8d1f\u8d23\uff1f",
    ),
  ).toBeTruthy();
  expect(screen.getByText("\u5de5\u5355\u5df2\u767b\u8bb0")).toBeTruthy();
  expect(screen.getByText("Open")).toBeTruthy();
  expect(screen.getByText("/main/Ledger")).toBeTruthy();
});
