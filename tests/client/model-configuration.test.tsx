// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ModelEditor } from "../../apps/studio/src/features/providers/ModelEditor";
import {
  profile,
  replaceProfile,
} from "../../packages/client-core/providers/model-profiles";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { SchemaFields } from "../../apps/studio/src/features/shared/SchemaFields";
import { validateBody } from "../../packages/client-core/settings/schema-tools";

afterEach(() => {
  cleanup();
  localStorage.clear();
});
const model = {
  name: "test-model",
  context_window_tokens: 128000,
  max_output_tokens: 8000,
  vision: true,
  tool_calling: true,
  structured_output: true,
  reasoning: true,
  reasoning_effort_levels: ["low", "medium", "high"],
  reasoning_effort: "medium",
};

it("saves an explicitly independent input window without subtracting output capacity", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor
        initial={profile({
          ...model,
          context_window_tokens: 4000,
          max_output_tokens: 8000,
        })}
        onSave={save}
        onCancel={vi.fn()}
        error=""
      />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Context capacity type" }));
  fireEvent.click(screen.getByRole("option", { name: "Independent input window" }));
  fireEvent.click(screen.getByRole("button", { name: "Save model" }));
  expect(save.mock.calls[0][0]).toMatchObject({
    context_window_kind: "input",
    context_window_tokens: 4000,
    max_output_tokens: 8000,
  });
});

it("edits the shared context window and declared effort without an input-limit field", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor
        initial={profile(model)}
        onSave={save}
        onCancel={vi.fn()}
        error=""
      />
    </PreferencesProvider>,
  );
  expect(
    (
      screen.getByRole("spinbutton", {
        name: "Context window tokens",
      }) as HTMLInputElement
    ).value,
  ).toBe("128000");
  expect(
    screen.queryByRole("spinbutton", { name: "Input token limit" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Reasoning effort" }));
  fireEvent.click(screen.getByRole("option", { name: "high" }));
  fireEvent.click(screen.getByRole("button", { name: "Save model" }));
  expect(save.mock.calls[0][0]).toMatchObject({
    context_window_tokens: 128000,
    max_output_tokens: 8000,
    reasoning_effort: "high",
  });
  expect(save.mock.calls[0][0]).not.toHaveProperty("max_input_tokens");
});

it("exposes the same new fields inside provider creation schema forms", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const change = vi.fn();
  render(
    <PreferencesProvider>
      <SchemaFields
        schema={{ $ref: "#/components/schemas/ModelProfile" }}
        value={model}
        onChange={change}
      />
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole("spinbutton", { name: "Context window tokens" }),
  ).toBeTruthy();
  expect(screen.queryByText("Max input tokens")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Reasoning effort" }));
  fireEvent.click(screen.getByRole("option", { name: "low" }));
  expect(change.mock.calls[0][0]).toMatchObject({
    context_window_tokens: 128000,
    reasoning_effort: "low",
  });
  expect(change.mock.calls[0][0]).not.toHaveProperty("max_input_tokens");
});

it("omits a cleared effort so the provider chooses its default", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor initial={model} onSave={save} onCancel={vi.fn()} error="" />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Reasoning effort" }));
  fireEvent.click(screen.getByRole("option", { name: "Provider default" }));
  fireEvent.click(screen.getByRole("button", { name: "Save model" }));
  expect(save.mock.calls[0][0]).not.toHaveProperty("reasoning_effort");
});

it("permits an explicit custom effort when supported levels are unknown", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor
        initial={{
          ...model,
          reasoning_effort_levels: [],
          reasoning_effort: null,
        }}
        onSave={save}
        onCancel={vi.fn()}
        error=""
      />
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: "Reasoning effort" }), {
    target: { value: "custom-high" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save model" }));
  expect(save.mock.calls[0][0]).toHaveProperty(
    "reasoning_effort",
    "custom-high",
  );
});

it("clears effort settings when reasoning is disabled", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor initial={model} onSave={save} onCancel={vi.fn()} error="" />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("switch", { name: "Reasoning" }));
  fireEvent.click(screen.getByRole("button", { name: "Save model" }));
  expect(save.mock.calls[0][0]).toMatchObject({
    reasoning: false,
    reasoning_effort_levels: [],
  });
  expect(save.mock.calls[0][0].reasoning_effort).toBeUndefined();
});

it.each([
  [{ context_window_tokens: 8000 }, "larger than the output"],
  [{ reasoning: false }, "Enable reasoning"],
  [{ reasoning_effort: "max" }, "declared levels"],
  [{ reasoning_effort_levels: ["high", "high"] }, "must be unique"],
  [{ reasoning_effort: "High" }, "lowercase letter"],
])(
  "rejects invalid model semantics before provider submission: %s",
  (change, expected) => {
    const issues = validateBody("createProvider", {
      definition: {
        name: "Test",
        protocol: "openai_chat",
        base_url: "http://127.0.0.1/v1",
        model_profiles: [{ ...model, ...change }],
      },
      write_scope: { scope: "user" },
    });
    expect(issues.join(" ")).toContain(expected);
  },
);

it("blocks a context window that leaves no room for input in the model editor", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor initial={model} onSave={save} onCancel={vi.fn()} error="" />
    </PreferencesProvider>,
  );
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Context window tokens" }),
    { target: { value: "8000" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save model" }));
  expect(screen.getByRole("alert").textContent).toContain("larger than");
  expect(save).not.toHaveBeenCalled();
});
it("fills a manual model and restores documented defaults while leaving saved edits intact", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const save = vi.fn();
  render(
    <PreferencesProvider>
      <ModelEditor initial={{}} definition={{integration_id:"chatdeepseek",base_url:"https://api.deepseek.com"}}
        onSave={save} onCancel={vi.fn()} error="" />
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByPlaceholderText("e.g. custom-model-v2"), {target:{value:"deepseek-v4-pro"}});
  const limit = screen.getByRole("spinbutton", {name:"Model output ceiling"}) as HTMLInputElement;
  expect(limit.value).toBe("393216");
  fireEvent.change(limit, {target:{value:"32768"}});
  fireEvent.click(screen.getByRole("button",{name:"Save model"}));
  expect(save.mock.calls[0][0]).toMatchObject({
    name:"deepseek-v4-pro",max_output_tokens:32768,reasoning_effort:"high",vision:false,
  });
  fireEvent.click(screen.getByRole("button",{name:"Restore model defaults"}));
  expect(limit.value).toBe("393216");
});

it("retains explicit changes when local API metadata arrives after the model ID", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({language:"en"}));
  const save = vi.fn();
  const props = { initial:{}, definition:{protocol:"openai_chat",base_url:"https://private.example/v1"},
    onSave:save, onCancel:vi.fn(),error:"" };
  const view = render(<PreferencesProvider><ModelEditor {...props} /></PreferencesProvider>);
  fireEvent.change(screen.getByPlaceholderText("e.g. custom-model-v2"), {target:{value:"private-chat"}});
  fireEvent.change(screen.getByRole("spinbutton",{name:"Model output ceiling"}),{target:{value:"2048"}});
  const candidates = [{name:"private-chat",context_window_tokens:32000,max_output_tokens:8192,
    reasoning_effort_default:"low",tool_calling:true,structured_output:false}];
  view.rerender(<PreferencesProvider><ModelEditor {...props} candidates={candidates} /></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button",{name:"Save model"}));
  expect(save.mock.calls[0][0]).toMatchObject({context_window_tokens:32000,max_output_tokens:2048,
    tool_calling:true,reasoning:true,reasoning_effort:"low",structured_output:false});
});

it("does not rewrite overrides when reopening an existing model", () => {
  localStorage.setItem("zeek-studio-appearance",JSON.stringify({language:"en"}));
  const save=vi.fn();
  const initial={...model,name:"gpt-6.1-terra",reasoning_effort:"low",structured_output:false};
  render(<PreferencesProvider><ModelEditor initial={initial} definition={{base_url:"https://api.openai.com/v1",
    protocol:"openai_responses"}} onSave={save} onCancel={vi.fn()} error="" /></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button",{name:"Save model"}));
  expect(save.mock.calls[0][0]).toMatchObject(initial);
});
