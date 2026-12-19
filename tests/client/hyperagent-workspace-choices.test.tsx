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
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { ClientContext } from "../../apps/studio/src/state/client-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

function setup(overrides: Partial<ClientContext> = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ workspaceId: "an-unrelated-workspace", ...overrides });
  const view = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  render(view());
  return { context, view };
}
const reply = (data: unknown) => ({ status: 200, headers: {}, data });

const activity = () => within(screen.getByRole("complementary", { name: "Activity" }));

it.each([false, true])("confirms the only workspace without sending the draft (retry: %s)", async (retry) => {
  const workspace = { id: "workspace_release_docs", name: "Release Docs", root_path: "/release/docs" };
  const choice = {
    id: "choice", version: 4, source_input_id: "source", input_revision: 1,
    outcome: "Read release notes", state: "needs_choice", candidates: [workspace],
  };
  const accepted = { ...choice, objective_id: "release", state: "registered", workspace, work_item_id: "work" };
  let attempts = 0;
  let registered = false;
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return reply({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return reply({
      id: "release", title: "Release review", intent: "active", input_revision: 1, planning: { status: "proposed" },
    });
    if (op === "listHyperObjectiveInputs") return reply({ items: [
      { id: "source", text: "Read the release notes.", input_revision: 1, issuer_kind: "user" },
    ] });
    if (op === "listHyperTargetResolutions") return reply({ items: [registered ? accepted : choice] });
    if (op === "getHyperTask" && registered) return reply({
      id: "work", objective_id: "release", outcome: choice.outcome, workspace_name: workspace.name, state: "registered",
    });
    if (op === "answerHyperTargetResolution") {
      attempts++;
      if (retry && attempts === 1) throw Error("Lost confirmation response");
      registered = true;
      return reply(accepted);
    }
    return reply({ items: [] });
  });
  setup({ objectiveSource: { databaseEpoch: "epoch", objectiveId: "release", inputId: "source", revision: 1 } });
  await screen.findByRole("button", { name: "Show full conversation" });
  fireEvent.click(screen.getByRole("button", { name: "Show full conversation" }));
  fireEvent.click(await activity().findByRole("button", { name: /Read release notes.*Choose a workspace/ }));
  const confirm = await activity().findByRole("button", { name: "Confirm workspace" });
  const draft = screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "Keep this as an unsent draft." } });
  fireEvent.click(confirm);
  if (retry) {
    await screen.findByText("Lost confirmation response");
    fireEvent.click(screen.getByRole("button", { name: "Confirm workspace" }));
  }
  await screen.findByText("Work item registered");
  expect(draft.value).toBe("Keep this as an unsent draft.");
  expect(bridge.request.mock.calls.some(([op]) => op === "submitHyperObjectiveInput")).toBe(false);
  const calls = bridge.request.mock.calls.filter(([op]) => op === "answerHyperTargetResolution");
  expect(calls).toHaveLength(retry ? 2 : 1);
  expect(calls[0][1]).toEqual({
    path: { objective_id: "release", resolution_id: "choice" },
    headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
    body: { database_epoch: "epoch", text: workspace.id },
  });
  if (retry) expect(calls[1][1]).toEqual(calls[0][1]);
});

it.each(["normal", "lost response", "navigate and edit", "two questions", "natural reply", "natural two questions"])(
  "keeps a workspace answer tied to its displayed question (%s)",
  async (scenario) => {
    const answer = scenario.startsWith("natural") ? "\u652f\u4ed8\u4e3b\u7ebf\u90a3\u4e2a" : "2";
    const choice = {
      id: "choice-a",
      version: 3,
      source_input_id: "source",
      input_revision: 1,
      outcome: "Reconcile totals",
      state: "needs_choice",
      candidates: [
        { id: "a", name: "ledger", root_path: "/main/ledger" },
        { id: "b", name: "ledger", root_path: "/lab/ledger", aliases: ["\u652f\u4ed8\u4e3b\u7ebf"] },
      ],
    };
    let registered = false;
    let releaseAnswer: (() => void) | undefined;
    bridge.request.mockImplementation(async (op) => {
      if (op === "getHyperAgent") return reply({ database_epoch: "epoch" });
      if (op === "listHyperObjectives")
        return reply({ items: [{ id: "o", title: "Check the ledger" }] });
      if (op === "getHyperObjective")
        return reply({
          id: "o",
          intent: "active",
          version: 2,
          input_revision: 1,
          planning: { status: "proposed" },
        });
      if (op === "listHyperObjectiveInputs")
        return reply({
          items: [
            { id: "source", text: "Check the ledger", input_revision: 1 },
          ],
        });
      if (op === "listHyperTargetResolutions")
        return reply({
          items: [
            registered
              ? {
                  ...choice,
                  state: "registered",
                  work_item_id: "item",
                  workspace: choice.candidates[1],
                  answer_text: answer,
                }
              : choice,
            ...(scenario.endsWith("two questions")
              ? [{ ...choice, id: "choice-b", outcome: "Check receipts" }]
              : []),
          ],
        });
      const task = { id: "item", objective_id: "o", workspace_name: "ledger", outcome: choice.outcome, state: "registered" };
      if (op === "listHyperTasks") return reply({ items: registered ? [task] : [] });
      if (op === "getHyperTask" && registered) return reply(task);
      if (op === "answerHyperTargetResolution") {
        const first = !registered;
        registered = true;
        if (scenario === "lost response" && first)
          throw Error("Lost response after commit");
        if (scenario === "navigate and edit")
          await new Promise<void>((resolve) => {
            releaseAnswer = resolve;
          });
        return reply({
          ...choice,
          objective_id: "o",
          state: "registered",
          work_item_id: "item",
        });
      }
      return reply({});
    });
    const { context } = setup();
    fireEvent.click(
      await screen.findByRole("button", { name: "Objective history" }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Check the ledger" }),
    );
    const row = await activity().findByRole("button", { name: /Reconcile totals.*Choose a workspace/ });
    fireEvent.click(row);
    expect(await activity().findByText("/lab/ledger")).toBeTruthy();
    fireEvent.click(activity().getByRole("button", { name: "Back to activity" }));
    fireEvent.change(
      screen.getByRole("textbox", { name: "Message HyperAgent" }),
      { target: { value: answer } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    if (scenario.endsWith("two questions")) {
      await screen.findByText("Choose which question to answer.");
      expect(
        bridge.request.mock.calls.some(
          ([op]) =>
            op === "submitHyperObjectiveInput" ||
            op === "answerHyperTargetResolution",
        ),
      ).toBe(false);
      fireEvent.click(await activity().findByRole("button", { name: /Reconcile totals.*Choose a workspace/ }));
      fireEvent.click(await activity().findByRole("button", { name: "Reply to this question" }));
      const main = screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
      expect(main.value).toBe(answer);
      fireEvent.change(activity().getByRole("textbox", { name: "Candidate number, name or path" }),
        { target: { value: answer } });
      fireEvent.click(activity().getByRole("button", { name: "Confirm workspace" }));
    }
    if (scenario === "navigate and edit") {
      await waitFor(() => expect(releaseAnswer).toBeDefined());
      fireEvent.click(
        screen.getByRole("button", { name: "Workspace directory" }),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Conversation" }),
      );
      fireEvent.change(
        await screen.findByRole("textbox", { name: "Message HyperAgent" }),
        { target: { value: "A newer unsent message" } },
      );
      await act(async () => {
        releaseAnswer?.();
      });
      fireEvent.click(
        screen.getByRole("button", { name: "Workspace directory" }),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Conversation" }),
      );
      expect(
        (
          (await screen.findByRole("textbox", {
            name: "Message HyperAgent",
          })) as HTMLTextAreaElement
        ).value,
      ).toBe("A newer unsent message");
    }
    if (scenario === "lost response") {
      await screen.findByText("Lost response after commit");
      act(() => {
        context.api.refresh("listHyperTargetResolutions", { objective_id: "o" });
        context.api.refresh("listHyperTasks", { objective_id: "o" });
      });
      await activity().findByText("Work item registered");
      fireEvent.click(screen.getByRole("button", { name: "Retry submission" }));
      await waitFor(() => {
        const attempts = bridge.request.mock.calls.filter(
          ([op]) => op === "answerHyperTargetResolution",
        );
        expect(attempts).toHaveLength(2);
        expect(attempts[0][1]).toEqual(attempts[1][1]);
      });
    }
    await waitFor(() =>
      expect(bridge.request).toHaveBeenCalledWith(
        "answerHyperTargetResolution",
        {
          path: { objective_id: "o", resolution_id: "choice-a" },
          headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
          body: { database_epoch: "epoch", text: answer },
        },
      ),
    );
    await activity().findByText("Work item registered");
    expect(
      bridge.request.mock.calls.some(
        ([op]) => op === "submitHyperObjectiveInput",
      ),
    ).toBe(false);
  },
);
