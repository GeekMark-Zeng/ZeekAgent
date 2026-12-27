// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { ModelAssignments } from "../../apps/studio/src/features/settings/ModelAssignments";
import { MemorySettings } from "../../apps/studio/src/features/settings/MemorySettings";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const providers = [
  {
    id: "provider-a",
    enabled: true,
    source: { scope: "user_zeek" },
    definition: {
      name: "Primary",
      model_profiles: [{ name: "assistant" }, { name: "fast" }],
      embedding_profile: { model: "embed-a" },
    },
  },
  {
    id: "provider-project",
    enabled: true,
    source: { scope: "workspace_zeek" },
    definition: {
      name: "Project",
      embedding_profile: { model: "embed-project" },
    },
  },
  {
    id: "provider-disabled",
    enabled: false,
    source: { scope: "user_zeek" },
    definition: {
      name: "Disabled",
      embedding_profile: { model: "embed-disabled" },
    },
  },
];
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
});
function show(kind: "models" | "memory", initial: RecordValue = {}) {
  const change = vi.fn();
  const context = clientContext({ connected: false });
  context.api.set("listProviders", {}, { items: providers });
  function Draft() {
    const [value, setValue] = useState(initial);
    const onChange = (next: RecordValue) => {
      change(next);
      setValue(next);
    };
    return kind === "models" ? (
      <ModelAssignments value={value} onChange={onChange} />
    ) : (
      <MemorySettings value={value} onChange={onChange} />
    );
  }
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Draft />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { ...view, context, change };
}
function choose(label: string, option: string) {
  fireEvent.click(screen.getByRole("button", { name: label }));
  fireEvent.click(screen.getByRole("option", { name: option }));
}

it("keeps model search usable when a detached window cannot receive the selection", async () => {
  const { change } = show("models");
  vi.stubGlobal("zeekDesktop", {
    menus: { onClosed: () => () => {}, prepare: () => new Promise<void>(() => {}) },
  });
  try {
    fireEvent.click(screen.getByRole("button", { name: "Default session model" }));
    const search = await screen.findByRole("textbox", { name: "Search models" });
    fireEvent.change(search, { target: { value: "fast" } });
    fireEvent.click(screen.getByRole("option", { name: "fast · Primary" }));
    expect(change).toHaveBeenCalledWith({ default_model_ref: "provider-a/fast" });
  } finally {
    vi.unstubAllGlobals();
  }
});

it("distinguishes an unset service default from auxiliary model inheritance", () => {
  show("models");
  expect(
    screen.getByRole("button", { name: "Default session model" }).textContent,
  ).toContain("No service default");
  expect(
    screen.getByRole("button", { name: "Intent classification model" })
      .textContent,
  ).toContain("Use session model");
  expect(
    screen.getByRole("button", { name: "Summary model" }).textContent,
  ).toContain("Use session model");
  expect(
    screen.getByText(
      "Used when a session, agent, or workspace has not selected a model.",
    ),
  ).toBeTruthy();
});

it("displays a named model preference without silently normalizing its saved value", () => {
  const { change } = show("models", { default_model_ref: "Primary/assistant" });
  fireEvent.click(
    screen.getByRole("button", { name: "Default session model" }),
  );
  const selected = screen.getByRole("option", { name: "assistant · Primary" });
  expect(selected.getAttribute("aria-selected")).toBe("true");
  expect(
    screen.queryByText("Saved selection; currently unavailable."),
  ).toBeNull();
  fireEvent.click(selected);
  expect(change).not.toHaveBeenCalled();
});

it("searches model choices and preserves all other draft settings", () => {
  const initial = {
    default_model_ref: null,
    context: { tool_preview_chars: 2000 },
    memory: { top_k: 8 },
  };
  const { change } = show("models", initial);
  fireEvent.click(
    screen.getByRole("button", { name: "Default session model" }),
  );
  fireEvent.change(screen.getByRole("textbox", { name: "Search models" }), {
    target: { value: "fast" },
  });
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.click(screen.getByRole("option", { name: "fast · Primary" }));
  expect(change).toHaveBeenLastCalledWith({
    ...initial,
    default_model_ref: "provider-a/fast",
  });
});

it("updates and clears a nested role without dropping sibling settings", () => {
  const initial = {
    default_model_ref: "provider-a/assistant",
    pipeline: { enabled: true, intent: "auto", intent_model_ref: null },
    context: { tool_preview_chars: 2000 },
  };
  const { change } = show("models", initial);
  choose("Intent classification model", "fast · Primary");
  expect(change).toHaveBeenLastCalledWith({
    ...initial,
    pipeline: { ...initial.pipeline, intent_model_ref: "provider-a/fast" },
  });
  choose("Intent classification model", "Use session model");
  expect(change).toHaveBeenLastCalledWith(initial);
});

it("keeps unavailable extraction and embedding selections visible without rewriting them", () => {
  const { change } = show("memory", {
    extraction_model_ref: "missing/model",
    embedding_provider_ref: "missing-provider",
  });
  for (const [label, value] of [
    ["Memory extraction model", "missing/model"],
    ["Embedding provider", "missing-provider"],
  ]) {
    const trigger = screen.getByRole("button", { name: label });
    expect(trigger.textContent).toContain(value);
    fireEvent.click(trigger);
    const option = screen.getByRole("option", {
      name: value,
    }) as HTMLButtonElement;
    expect(option.getAttribute("aria-selected")).toBe("true");
    expect(option.disabled).toBe(true);
    fireEvent.keyDown(option, { key: "Escape" });
  }
  expect(change).not.toHaveBeenCalled();
});

it("offers eligible embedding providers and lets keyword-only mode clear the reference", () => {
  const initial = {
    automatic_extraction: true,
    extraction_model_ref: "provider-a/fast",
    top_k: 7,
    embedding_provider_ref: null,
  };
  const { change } = show("memory", initial);
  fireEvent.click(screen.getByRole("button", { name: "Embedding provider" }));
  expect(screen.queryByRole("option", { name: /Project/ })).toBeNull();
  expect(screen.queryByRole("option", { name: /Disabled/ })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "Search providers" }), {
    target: { value: "embed-a" },
  });
  fireEvent.click(screen.getByRole("option", { name: "Primary · embed-a" }));
  expect(change).toHaveBeenLastCalledWith({
    ...initial,
    embedding_provider_ref: "provider-a",
  });
  choose("Embedding provider", "Keyword search only");
  expect(change).toHaveBeenLastCalledWith(initial);
});

it("keeps retrieval tuning collapsed while retaining editable values and unrelated settings", () => {
  const initial = {
    automatic_extraction: true,
    retrieval_enabled: false,
    top_k: 7,
    extraction_model_ref: "provider-a/fast",
  };
  const { change } = show("memory", initial);
  const summary = screen.getByText("Advanced retrieval");
  const details = summary.closest("details")!;
  expect(details.open).toBe(false);
  fireEvent.click(summary);
  expect(details.open).toBe(true);
  const input = screen.getByRole("spinbutton", {
    name: "Maximum results",
  }) as HTMLInputElement;
  expect(input.value).toBe("7");
  fireEvent.change(input, { target: { value: "10" } });
  expect(change).toHaveBeenLastCalledWith({ ...initial, top_k: 10 });
  expect(
    screen.queryByRole("spinbutton", { name: "Maximum injected tokens" }),
  ).toBeNull();
});

it("changes extraction and retrieval independently without resetting model choices", () => {
  const initial = {
    automatic_extraction: false,
    retrieval_enabled: true,
    extraction_model_ref: "provider-a/fast",
    embedding_provider_ref: "provider-a",
  };
  const { change } = show("memory", initial);
  fireEvent.click(screen.getByRole("switch", { name: "Automatic extraction" }));
  expect(change).toHaveBeenLastCalledWith({
    ...initial,
    automatic_extraction: true,
  });
  fireEvent.click(screen.getByRole("switch", { name: "Memory retrieval" }));
  expect(change).toHaveBeenLastCalledWith({
    ...initial,
    automatic_extraction: true,
    retrieval_enabled: false,
  });
});

it("shows readable memory management actions with their original destinations", () => {
  const { context } = show("memory");
  for (const name of [
    "Manage memory entries",
    "Rebuild memory index",
    "View extraction jobs",
  ]) {
    const action = screen.getByRole("button", { name });
    expect(within(action).getByText(name).closest(".sr-only")).toBeNull();
    fireEvent.click(action);
  }
  expect(context.navigate).toHaveBeenCalledWith("memories");
  expect(context.navigate).toHaveBeenCalledWith("activity");
  expect(context.openAction).toHaveBeenCalledWith({
    operation: "rebuildMemoryIndex",
  });
});
