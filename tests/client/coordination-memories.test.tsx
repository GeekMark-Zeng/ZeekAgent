// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SettingsPage } from "../../apps/studio/src/features/settings/SettingsPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); vi.resetAllMocks(); });

it("shows the actual report passage before a proposed lesson can be confirmed", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const report = { id: "report", kind: "result", task_id: "ferry", workspace_name: "Harbor",
    version: 1, digest: "digest", run_id: "run", generation: 1 };
  const row = { id: "lesson", content: "Check the ferry manifest.", version: 1, status: "active",
    basis: { strength: "inferred_experience", objective_id: "cargo", report, start_offset: 2, end_offset: 17 } };
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown = { items: [] };
    if (op === "listHyperMemories") data = { database_epoch: "epoch", items: [row] };
    if (op === "listHyperTaskReports")
      data = { items: [{ ...report, summary: "\u{1f6a2} Signed manifest verified." }] };
    if (op === "confirmHyperMemory") {
      expect(options.path).toEqual({ memory_id: "lesson" });
      expect(options.headers["If-Match"]).toBe('"1"');
      expect(options.body).toEqual({ database_epoch: "epoch" });
      row.basis.strength = "confirmed_experience";
      row.version++;
      data = { id: "lesson", version: 2 };
    }
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <SettingsPage category="Memory" theme="dark" setTheme={() => {}} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Coordination memory" }));
  fireEvent.click(await screen.findByRole("button", { name: /Check the ferry manifest.*Awaiting confirmation/ }));
  expect(screen.queryByRole("button", { name: "Correct preference" })).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperTaskReports")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Source report" }));
  expect((await screen.findByText("Signed manifest")).tagName).toBe("MARK");
  fireEvent.click(screen.getByRole("button", { name: "Use in future coordination" }));
  await screen.findByRole("button", { name: /Check the ferry manifest.*Confirmed experience/ });
});

it("reads the original instruction on demand and confirms a versioned correction or forget", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({language:"en"}));
  const original = "Remember for future coordination: Name the dock owner.";
  const row = { id:"old", version:1, content:"Name the dock owner.", status:"active",
    basis:{objective_id:"harbor",input_id:"instruction",input_revision:2,strength:"user_statement"} };
  let entries = [row];
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown = {items:[]};
    switch (op) {
      case "getServiceSettings": return new Promise(() => {});
      case "getHyperAgent": data = {database_epoch:"epoch"}; break;
      case "listHyperMemories": data = {database_epoch:"epoch",items:entries}; break;
      case "listHyperObjectiveInputs": data = {items:[{id:"instruction", input_revision:2, text:original}]}; break;
      case "reviseHyperMemory":
        entries = [{...row, id:"new", content:options.body.content}, {...row,version:2,status:"superseded"}];
        data = {id:"new",version:1,supersedes:"old"}; break;
      case "forgetHyperMemory": entries = entries.filter(value => value.id !== "new");
        data = {id:"new",version:2}; break;
    }
    return {status:200,headers:{},data};
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <SettingsPage category="Memory" theme="dark" setTheme={() => {}} />
  </ClientTestContext></PreferencesProvider>);
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperMemories")).toBe(false);
  const manager = await screen.findByRole("button",{name:"Coordination memory"});
  expect(manager.matches(":disabled")).toBe(false);
  fireEvent.click(manager);
  fireEvent.click(await screen.findByRole("button",{name:/Name the dock owner/}));
  fireEvent.click(screen.getByRole("button",{name:"Original instruction"}));
  expect(await screen.findByText(original)).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"Correct preference"}));
  fireEvent.change(screen.getByRole("textbox",{name:"Preference text"}),{target:{value:"Name the cargo receiver."}});
  fireEvent.click(screen.getByRole("button",{name:"Save correction"}));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("reviseHyperMemory",expect.objectContaining({
    path:{memory_id:"old"},body:{database_epoch:"epoch",content:"Name the cargo receiver."},
    headers:expect.objectContaining({"If-Match":'"1"'}),
  })));
  fireEvent.click(await screen.findByRole("button",{name:/Name the cargo receiver/}));
  fireEvent.click(screen.getByRole("button",{name:"Forget preference"}));
  expect(bridge.request.mock.calls.some(([op]) => op === "forgetHyperMemory")).toBe(false);
  fireEvent.click(screen.getByRole("button",{name:"Confirm forget"}));
  await waitFor(() => expect(screen.queryByRole("button",{name:/Name the cargo receiver/})).toBeNull());
});
