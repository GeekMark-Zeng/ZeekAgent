// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { ContextPanel } from "../src/features/conversation/ContextPanel";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../src/preferences";
afterEach(() => {
  cleanup();
  localStorage.clear();
});
function show(diagnostics: unknown[], invocationId?: string) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    invocationId ? "getInvocationContext" : "getSessionContext",
    {
      path: invocationId
        ? { invocation_id: invocationId }
        : { session_id: "session" },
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
        <ContextPanel sessionId="session" invocationId={invocationId} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}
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
    "Conversation messages",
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
            budget_truncated: true,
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
  show([{ code: "project_brief_omitted", details: { budget_tokens: 32 } }]);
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
