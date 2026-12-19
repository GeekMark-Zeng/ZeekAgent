// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import {
  ProviderAuthentication,
  type ProviderAuthDraft,
} from "../../apps/studio/src/features/providers/ProviderAuthentication";
import { ProviderTargetFields } from "../../apps/studio/src/features/providers/ProviderTargetFields";
import { ProviderSettings } from "../../apps/studio/src/features/providers/ProviderSettings";
import { ProviderSelect } from "../../apps/studio/src/features/providers/ProviderSelect";
import { ClientTestContext, clientContext } from "./client-test-context";
import { JobMonitor } from "../../apps/studio/src/features/shared/JobMonitor";

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
});

it("keeps the provider list and selected model count in agreement", () => {
  const context = clientContext({ connected: false });
  const one = {
    id: "provider-1",
    definition: { name: "Atlas", model_profiles: [{ name: "local" }] },
  };
  const many = {
    id: "provider-2",
    definition: { name: "Atlas Lab", model_profiles: [{ name: "a" }, { name: "b" }] },
  };
  context.api.set("listProviders", {}, { items: [one, many] });
  for (const provider of [one, many]) {
    context.api.set("getProvider", { path: { provider_id: provider.id } }, provider);
  }
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}><ProviderSettings /></ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByRole("button", { name: /^Atlas 1 model /, current: true })).toBeTruthy();
  expect(screen.getByText("1 configured model")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /^Atlas Lab 2 models / }));
  expect(screen.getByRole("button", { name: /^Atlas Lab 2 models /, current: true })).toBeTruthy();
  expect(screen.getByText("2 configured models")).toBeTruthy();
});

it.each([true, false])(
  "shows the model's availability when the probe job completes (valid=%s)",
  (valid) => {
    const context = clientContext({ connected: false });
    context.api.set(
      "getJob",
      { path: { job_id: "probe" } },
      {
        id: "probe",
        kind: "provider_test",
        status: "succeeded",
        result: {
          kind: "provider_test",
          valid,
          diagnostics: valid
            ? []
            : [
                {
                  code: "provider_test_timeout",
                  message: "The model availability test timed out.",
                  severity: "error",
                  details: { timeout_seconds: 20 },
                },
              ],
        },
      },
    );
    render(
      <PreferencesProvider>
        <ClientTestContext value={context}>
          <JobMonitor id="probe" />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    expect(screen.getByText("Model test")).toBeTruthy();
    expect(screen.getByText(valid ? "Available" : "Unavailable")).toBeTruthy();
    if (!valid)
      expect(screen.getByText("Test timed out after 20 seconds.")).toBeTruthy();
  },
);

it("keeps an unrecognized provider choice visible and selected until changed", () => {
  const changed = vi.fn();
  render(
    <PreferencesProvider>
      <ProviderSelect
        label="Protocol"
        icon="plug"
        value="future_protocol"
        options={[{ value: "openai_chat", label: "OpenAI Chat Completions" }]}
        onChange={changed}
      />
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole("button", { name: "Protocol" }).textContent,
  ).toContain("future_protocol");
  fireEvent.click(screen.getByRole("button", { name: "Protocol" }));
  expect(
    screen
      .getByRole("option", { name: "future_protocol" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("option", { name: "OpenAI Chat Completions" }),
  );
  expect(changed).toHaveBeenCalledExactlyOnceWith("openai_chat");
});

it("clears an entered API secret when changing authentication methods", () => {
  function Authentication() {
    const [auth, setAuth] = useState<ProviderAuthDraft>({
      mode: "key",
      secret: "",
      envVar: "EXAMPLE_KEY",
      reference: "",
    });
    return <ProviderAuthentication value={auth} onChange={setAuth} />;
  }
  render(
    <PreferencesProvider>
      <Authentication />
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "do-not-retain" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Authentication" }));
  fireEvent.click(screen.getByRole("option", { name: "Environment variable" }));
  expect(
    (screen.getByLabelText("Environment variable name") as HTMLInputElement)
      .value,
  ).toBe("EXAMPLE_KEY");
  fireEvent.click(screen.getByRole("button", { name: "Authentication" }));
  fireEvent.click(screen.getByRole("option", { name: "API Key" }));
  expect((screen.getByLabelText("API Key") as HTMLInputElement).value).toBe("");
});

it("changes cloud identity without retaining the former secret or identity fields", () => {
  const changed = vi.fn();
  const definition = {
    integration_id: "azurechatopenai",
    credential_ref: "credential_secret",
    azure_openai: { api_version: "2024-10-21" },
    cloud_identity: {
      mode: "azure_client_secret",
      tenant_id: "old",
      client_id: "old-client",
      sdk_runtime_ref: "sdk_saved",
    },
  };
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ProviderTargetFields definition={definition} onChange={changed} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Identity source" }));
  fireEvent.click(screen.getByRole("option", { name: "Azure CLI identity" }));
  expect(changed).toHaveBeenCalledExactlyOnceWith({
    ...definition,
    credential_ref: null,
    cloud_identity: { mode: "azure_cli", sdk_runtime_ref: "sdk_saved" },
  });
});

it("localizes menu labels while leaving model identifiers unchanged", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  render(
    <PreferencesProvider>
      <ProviderSelect
        label="Fallback model"
        icon="cpu"
        value="p/Enabled"
        options={[
          { value: "", label: "Provider default" },
          { value: "p/Enabled", label: "Enabled", literal: true },
        ]}
        onChange={vi.fn()}
      />
    </PreferencesProvider>,
  );
  const trigger = screen.getByRole("button");
  expect(trigger.textContent).toContain("Enabled");
  fireEvent.click(trigger);
  expect(
    screen
      .getByRole("option", { name: "Enabled" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(screen.queryByRole("option", { name: "Provider default" })).toBeNull();
  expect(screen.getAllByRole("option")).toHaveLength(2);
});
