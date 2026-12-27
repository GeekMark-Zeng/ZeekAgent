// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ProviderSettings } from "../../apps/studio/src/features/providers/ProviderSettings";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../../packages/design-system/i18n";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

const existing = {
  name: "existing",
  context_window_tokens: 32000,
  max_output_tokens: 4096,
  vision: false,
  tool_calling: true,
  structured_output: false,
};
const provider = {
  id: "p1",
  version: 7,
  enabled: true,
  source: { scope: "user_zeek", writable: true },
  definition: {
    name: "Example",
    protocol: "openai_chat",
    base_url: "https://example.com/v1",
    credential_ref: "credential_kept",
    model_profiles: [existing],
    fallback_model_refs: ["p1/existing"],
  },
};
const candidates = [
  { name: "undated", display_name: "Unknown date" },
  { name: "older", created_at: "2024-05-01T00:00:00Z" },
  {
    name: "recent",
    display_name: "Newest model",
    created_at: "2026-11-01T00:00:00Z",
  },
  { name: "existing", created_at: "2025-01-01T00:00:00Z" },
].map((value) => ({ kind: "discovered", ...value }));

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  bridge.request.mockReset();
});

function setup(catalog: Record<string, unknown>[] = candidates, definition = provider.definition) {
  const context = clientContext();
  const configured = { ...provider, definition };
  context.api.set("listProviders", {}, { items: [configured] });
  context.api.set("getProvider", { path: { provider_id: "p1" } }, configured);
  context.api.set(
    "listProviderModels",
    { path: { provider_id: "p1" } },
    {
      items: catalog,
      next_cursor: "old-pagination",
    },
  );
  context.api.set(
    "getJob",
    { path: { job_id: "discovery" } },
    {
      id: "discovery",
      kind: "model_discovery",
      status: "succeeded",
      result: { kind: "model_discovery", models: candidates },
    },
  );
  const mutate = context.api.mutate.bind(context.api);
  vi.spyOn(context.api, "list").mockResolvedValue(catalog);
  vi.spyOn(context.api, "mutate").mockImplementation(
    async (operation, options) =>
      operation === "discoverProviderModels"
        ? { status: 202, headers: {}, data: { job_id: "discovery" } }
        : mutate(operation, options),
  );
  vi.spyOn(context.api, "refresh").mockImplementation(() => {});
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderSettings />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, view };
}

async function openDiscovery() {
  fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
  const dialog = await screen.findByRole("dialog", { name: "Discover models" });
  await within(dialog).findByRole("checkbox", { name: "recent" });
  return dialog;
}

it("moves discovery into a searchable newest-first multi-select dialog without inline pagination", async () => {
  const { context } = setup();
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  expect(screen.queryByText("older")).toBeNull();
  const dialog = await openDiscovery();
  const rows = within(dialog)
    .getAllByRole("checkbox")
    .filter(
      (row) => row.getAttribute("aria-label") !== "Select visible models",
    );
  expect(rows.map((row) => row.getAttribute("aria-label"))).toEqual([
    "recent",
    "existing",
    "older",
    "undated",
  ]);
  expect(
    (
      within(dialog).getByRole("checkbox", {
        name: "existing",
      }) as HTMLInputElement
    ).disabled,
  ).toBe(true);
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "recent" }));
  fireEvent.change(
    within(dialog).getByRole("searchbox", { name: "Search models" }),
    { target: { value: "old" } },
  );
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "older" }));
  fireEvent.change(
    within(dialog).getByRole("searchbox", { name: "Search models" }),
    { target: { value: "newest" } },
  );
  expect(
    (
      within(dialog).getByRole("checkbox", {
        name: "recent",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(context.api.mutate).not.toHaveBeenCalled();
  expect(bridge.request).not.toHaveBeenCalledWith(
    "patchProvider",
    expect.anything(),
  );
});

it("validates each selected model and saves them atomically with the captured provider version", async () => {
  setup();
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: provider,
  });
  const dialog = await openDiscovery();
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "recent" }));
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "older" }));
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Configure selected models" }),
  );
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Save selected models" }),
  );
  expect(within(dialog).getByRole("alert")).toBeTruthy();
  expect(bridge.request).not.toHaveBeenCalledWith(
    "patchProvider",
    expect.anything(),
  );
  for (const name of ["recent", "older"]) {
    fireEvent.click(
      within(dialog).getByRole("button", { name: `Configure ${name}` }),
    );
    fireEvent.change(
      within(dialog).getByRole("spinbutton", { name: "Context window tokens" }),
      { target: { value: "64000" } },
    );
    fireEvent.change(
      within(dialog).getByRole("spinbutton", { name: "Model output ceiling" }),
      { target: { value: "8192" } },
    );
  }
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Save selected models" }),
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const writes = bridge.request.mock.calls.filter(
    ([operation]) => operation === "patchProvider",
  );
  expect(writes).toHaveLength(1);
  expect(writes[0][1]).toMatchObject({
    path: { provider_id: "p1" },
    headers: { "If-Match": '"7"' },
  });
  const definition = writes[0][1].body.definition;
  expect(definition).toMatchObject({
    ...provider.definition,
    model_profiles: expect.any(Array),
  });
  expect(definition.model_profiles).toEqual([
    existing,
    ...["recent", "older"].map((name) =>
      expect.objectContaining({
        name,
        context_window_tokens: 64000,
        max_output_tokens: 8192,
        vision: false,
        tool_calling: false,
        capability_source: "declared",
      }),
    ),
  ]);
});

it("does not issue a second discovery while its existing job is still running", async () => {
  const { context } = setup();
  act(() =>
    context.api.set(
      "listProviderModels",
      { path: { provider_id: "p1" } },
      { items: [] },
    ),
  );
  act(() =>
    context.api.set(
      "getJob",
      { path: { job_id: "discovery" } },
      {
        id: "discovery",
        kind: "model_discovery",
        status: "running",
      },
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
  const dialog = await screen.findByRole("dialog", { name: "Discover models" });
  await waitFor(() => expect(context.api.mutate).toHaveBeenCalledTimes(1));
  fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
  fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
  await screen.findByRole("dialog", { name: "Discover models" });
  expect(context.api.mutate).toHaveBeenCalledTimes(1);
});

it("retains drafts on a version conflict without rebasing or retrying the mutation", async () => {
  const { context } = setup();
  bridge.request.mockRejectedValue(new Error("The resource version changed."));
  const dialog = await openDiscovery();
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "recent" }));
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Configure selected models" }),
  );
  fireEvent.change(
    within(dialog).getByRole("spinbutton", { name: "Context window tokens" }),
    { target: { value: "64000" } },
  );
  fireEvent.change(
    within(dialog).getByRole("spinbutton", { name: "Model output ceiling" }),
    { target: { value: "8192" } },
  );
  act(() =>
    context.api.set(
      "getProvider",
      { path: { provider_id: "p1" } },
      { ...provider, version: 8 },
    ),
  );
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Save selected models" }),
  );
  expect((await within(dialog).findByRole("alert")).textContent).toBe(
    "The resource version changed.",
  );
  const writes = bridge.request.mock.calls.filter(
    ([operation]) => operation === "patchProvider",
  );
  expect(writes).toHaveLength(1);
  expect(writes[0][1].headers).toEqual({ "If-Match": '"7"' });
  expect(
    (
      within(dialog).getByRole("spinbutton", {
        name: "Context window tokens",
      }) as HTMLInputElement
    ).value,
  ).toBe("64000");
});

it("localizes model selection while preserving provider model IDs", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  setup();
  const t = (value: string) => translate(value, "zh-CN");
  fireEvent.click(screen.getByRole("button", { name: t("Discover models") }));
  const dialog = await screen.findByRole("dialog", {
    name: t("Discover models"),
  });
  await within(dialog).findByRole("checkbox", { name: "recent" });
  expect(
    within(dialog).getByRole("searchbox", { name: t("Search models") }),
  ).toBeTruthy();
  expect(
    within(dialog).getByText(t("Newest first · undated last")),
  ).toBeTruthy();
  expect(within(dialog).queryByText("Newest first · undated last")).toBeNull();
  expect(
    within(dialog)
      .getByRole("checkbox", { name: "recent" })
      .getAttribute("aria-label"),
  ).toBe("recent");
});

it("waits for a versioned provider before allowing discovery", () => {
  const { context } = setup();
  act(() =>
    context.api.set("getProvider", { path: { provider_id: "p1" } }, {}),
  );
  const trigger = screen.getByRole("button", {
    name: "Discover models",
  }) as HTMLButtonElement;
  expect(trigger.disabled).toBe(true);
  fireEvent.click(trigger);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(context.api.mutate).not.toHaveBeenCalled();
});

it("prefills sourced capacities and effort levels while keeping the user's edits", async () => {
  setup([
    {
      kind: "discovered",
      name: "recent",
      context_window_tokens: 128000,
      context_window_kind: "shared",
      max_output_tokens: 16000,
      reasoning: true,
      reasoning_effort_levels: ["low", "medium", "high"],
      reasoning_effort_default: "medium",
      vision: true,
      tool_calling: true,
      structured_output: true,
      image_media_types: ["image/png", "image/jpeg"],
      metadata_sources: [
        {
          kind: "sdk",
          label: "langchain-example",
          version: "1.2.3",
          fields: ["context_window_tokens", "reasoning_effort_levels"],
        },
      ],
    },
  ]);
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: provider,
  });
  const dialog = await openDiscovery();
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "recent" }));
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Configure selected models" }),
  );
  expect(
    (
      within(dialog).getByRole("spinbutton", {
        name: "Context window tokens",
      }) as HTMLInputElement
    ).value,
  ).toBe("128000");
  expect(
    (
      within(dialog).getByLabelText(
        "Supported effort levels",
      ) as HTMLInputElement
    ).value,
  ).toBe("low, medium, high");
  expect(
    within(dialog).getByRole("button", { name: "Reasoning effort" })
      .textContent,
  ).toContain("medium");
  expect(within(dialog).getByText("langchain-example · 1.2.3")).toBeTruthy();
  expect(
    within(dialog).getByText(
      "SDK reference data; not an official capability guarantee.",
    ),
  ).toBeTruthy();
  fireEvent.change(
    within(dialog).getByRole("spinbutton", { name: "Context window tokens" }),
    { target: { value: "32000" } },
  );
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Restore initial values" }),
  );
  expect(
    (
      within(dialog).getByRole("spinbutton", {
        name: "Context window tokens",
      }) as HTMLInputElement
    ).value,
  ).toBe("128000");
  fireEvent.change(
    within(dialog).getByRole("spinbutton", { name: "Context window tokens" }),
    { target: { value: "96000" } },
  );
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Save selected models" }),
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const write = bridge.request.mock.calls.find(
    ([operation]) => operation === "patchProvider",
  );
  expect(write?.[1].body.definition.model_profiles[1]).toMatchObject({
    context_window_tokens: 96000,
    context_window_kind: "shared",
    max_output_tokens: 16000,
    reasoning_effort: "medium",
    reasoning_effort_levels: ["low", "medium", "high"],
    vision: true,
    tool_calling: true,
    structured_output: true,
    image_media_types: ["image/png", "image/jpeg"],
  });
  expect(write?.[1].body.definition.model_profiles[1]).not.toHaveProperty(
    "metadata_sources",
  );
});
it("saves an ID-only cached model with its documented defaults without typing any fields", async () => {
  const name = "gpt-6.3-astra";
  setup([{kind:"discovered",name}], {
    ...provider.definition, protocol:"openai_responses",base_url:"https://api.openai.com/v1",
  });
  bridge.request.mockResolvedValue({status:200,headers:{},data:provider});
  fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
  const dialog = within(await screen.findByRole("dialog", {name:"Discover models"}));
  fireEvent.click(await dialog.findByRole("checkbox",{name}));
  fireEvent.click(dialog.getByRole("button",{name:"Configure selected models"}));
  fireEvent.click(dialog.getByRole("button",{name:"Save selected models"}));
  expect(bridge.request.mock.calls.find(([op]) => op==="patchProvider")?.[1].body.definition.model_profiles[1])
    .toMatchObject({
      name, context_window_tokens:1050000, max_output_tokens:128000, vision:true,
      tool_calling:true, structured_output:true,reasoning:true,
      reasoning_effort_levels:["low","medium","high","xhigh","max"],
      image_media_types:["image/png","image/jpeg","image/webp","image/gif"],
    });
});
