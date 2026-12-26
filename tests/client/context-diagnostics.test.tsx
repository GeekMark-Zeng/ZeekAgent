// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { ContextDetail } from "../../apps/studio/src/features/conversation/trace-detail";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
afterEach(() => {
  cleanup();
  localStorage.clear();
});
function show(diagnostics: unknown[], invocationId?: string, language = "en") {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    "getInvocationContext",
    {
      path: { invocation_id: invocationId || "main" },
    },
    {
      diagnostics,
      estimated_input_tokens: 300,
      usage: { input_tokens: 450, source: "provider" },
    },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ContextDetail
          context={{
            diagnostics: diagnostics as RecordValue[],
            estimated_input_tokens: 300,
            usage: { input_tokens: 450, source: "provider" },
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}
it("shows Chinese tool labels and preserves provider identifiers on hover", () => {
  show([{
    code: "context_token_estimate",
    details: { tools_parameter_present: true, tool_names: ["run", "report_to_coordinator", "custom-tool"] },
  }], undefined, "zh-CN");
  expect(screen.getByText("\u6267\u884c\u547d\u4ee4").getAttribute("title")).toBe("run");
  expect(screen.getByText("\u5411\u534f\u8c03\u8005\u6c47\u62a5").getAttribute("title")).toBe("report_to_coordinator");
  expect(screen.getByText("custom-tool")).toBeTruthy();
});

it("shows observed token categories separately from provider usage", () => {
  show([
    {
      code: "context_token_estimate",
      details: {
        message_tokens: 200,
        system_tokens: 120,
        conversation_tokens: 80,
        tool_tokens: 90,
        response_format_tokens: 10,
        tools_parameter_present: true,
        tool_names: ["read_file", "use_skill"],
      },
    },
  ]);
  const estimate = screen.getByRole("region", { name: "Model input estimate" });
  for (const value of [
    "System instructions",
    "120",
    "Session messages",
    "80",
    "Tool definitions",
    "90",
    "Response format",
    "10",
    "read_file",
    "use_skill",
  ])
    expect(within(estimate).getByText(value)).toBeTruthy();
  expect(within(estimate).queryByText("450")).toBeNull();
});
it.each([false, true, undefined])(
  "distinguishes missing, empty and legacy tool observations: %s",
  (present) => {
    show([
      {
        code: "context_token_estimate",
        details: {
          message_tokens: 200,
          tools_parameter_present: present,
          ...(present === true ? { tool_names: [] } : {}),
        },
      },
    ]);
    const expected =
      present === false
        ? "The observer did not receive tool parameters. The request may still contain tools."
        : present === true
          ? "No named tools were observed in the supplied parameters."
          : "Tool parameter observation is unavailable.";
    expect(screen.getByText(expected)).toBeTruthy();
    expect(screen.queryByText("System instructions")).toBeNull();
  },
);
it("shows the captured execution environment, truncation and provenance for a child invocation", () => {
  show(
    [
      {
        code: "project_brief",
        details: {
          block_digest: "sha256:captured",
          snapshot: {
            execution_mode: "isolated",
            host_os: "win32",
            execution_os: "linux",
            shell_default: "sh",
            shell_availability_probed: false,
            shell_working_directory: "/workspace",
            file_tool_root: "C:/copies/run",
            overview_shortened: true,
            root_entries: [{ path: "src", kind: "directory" }],
            manifests: [{ path: "package.json", digest: "sha256:manifest" }],
          },
        },
      },
    ],
    "child",
  );
  const brief = screen.getByRole("region", { name: "Project brief" });
  for (const value of [
    "Included in model input",
    "linux",
    "win32",
    "/workspace",
    "sh",
    "Shell availability was not probed.",
    "Some project facts were omitted or truncated.",
  ])
    expect(within(brief).getByText(value)).toBeTruthy();
  expect(within(brief).getByText("Snapshot and provenance")).toBeTruthy();
  expect(brief.textContent).toContain("sha256:manifest");
});
it("shows an omitted brief without inventing project facts or an included status", () => {
  show([{ code: "project_brief_omitted", details: { available_input_tokens: 32 } }]);
  expect(screen.getByText("Project brief omitted")).toBeTruthy();
  expect(screen.getByText("32", { selector: "dd" })).toBeTruthy();
  expect(screen.queryByText("Included in model input")).toBeNull();
  expect(screen.queryByText("Execution OS")).toBeNull();
});
it("does not infer a project brief from a legacy context or discard unknown diagnostics", () => {
  show([
    { code: "future_diagnostic", details: { new_field: "retained-evidence" } },
  ]);
  expect(screen.queryByRole("region", { name: "Project brief" })).toBeNull();
  expect(screen.queryByText("Project brief omitted")).toBeNull();
  expect(document.body.textContent).toContain("retained-evidence");
});
it("shows the service's shell permission explanation without opening raw diagnostics", () => {
  show([
    {
      code: "shell_unavailable",
      severity: "warning",
      message: "Shell is blocked by frozen agent (permission=workspace_full).",
      details: { reason: "shell_permission_ceiling" },
    },
  ]);
  const panel = screen.getByRole("region", {
    name: "Command execution unavailable",
  });
  expect(
    within(panel).getByText(
      "Shell is blocked by frozen agent (permission=workspace_full).",
    ),
  ).toBeTruthy();
});
it.each([true, false])(
  "shows source previews only when the captured version matches: %s",
  (matches) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    const context = clientContext({ connected: false });
    context.api.set(
      "getInvocationContext",
      { path: { invocation_id: "main" } },
      {
        message_sources: [
          { id: "msg_opaque", version: 2, digest: "sha256:exact" },
        ],
        diagnostics: [],
        usage: {},
      },
    );
    context.api.set(
      "getMessage",
      { path: { message_id: "msg_opaque" } },
      {
        id: "msg_opaque",
        version: matches ? 2 : 3,
        content_digest: "sha256:exact",
        role: "user",
        content_blocks: [{ type: "text", text: "Implement the agreed plan." }],
      },
    );
    render(
      <PreferencesProvider>
        <ClientTestContext value={context}>
          <ContextDetail
            context={{
              message_sources: [
                { id: "msg_opaque", version: 2, digest: "sha256:exact" },
              ],
              diagnostics: [],
              usage: {},
            }}
          />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Session.*1/ }));
    if (matches) {
      expect(screen.getByText("Implement the agreed plan.")).toBeTruthy();
      expect(screen.getByText("You")).toBeTruthy();
    } else {
      expect(screen.queryByText("Implement the agreed plan.")).toBeNull();
      expect(
        screen.getByText(/This source has changed since capture/),
      ).toBeTruthy();
    }
    expect(screen.queryByText("Session · msg_opaque")).toBeNull();
  },
);
