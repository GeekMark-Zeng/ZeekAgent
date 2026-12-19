// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { CatalogDetails } from "../../apps/studio/src/features/shared/CatalogDetails";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function show(kind: string, data: Record<string, unknown>) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext({ connected: false, selectedSessionId: "" });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <CatalogDetails kind={kind} row={data} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("shows effective access and skills immediately, without substituting the requested tool allowlist", () => {
  show("agents", {
    definition: { type: "main", tools: ["*"], model_ref: "local/review", skills: ["release-notes"] },
    effective_tools: ["read_file", "list_directory"],
  });
  expect(screen.getByText("local/review")).toBeTruthy();
  expect(screen.getByText("read_file")).toBeTruthy();
  expect(screen.getByText("release-notes")).toBeTruthy();
  expect(screen.queryByText("*")).toBeNull();
});

it("explains a wildcard skill assignment in plain language", () => {
  show("agents", { definition: { type: "main", skills: ["*"] } });
  expect(screen.getByText("All available skills")).toBeTruthy();
});

it("explains where to use a skill before loading the full instructions", () => {
  show("skills", {
    definition: { name: "review", when_to_use: "Before packaging", body: "Full instructions" },
  });
  expect(screen.getByText("Before packaging")).toBeTruthy();
  expect(screen.queryByText("Full instructions")).toBeNull();
});

it("lists the installed plugin components as readable names instead of a JSON dump", () => {
  show("plugins", {
    components: [{ scope: "workspace", qualified_name: "team/release-notes", writable: false }],
  });
  expect(screen.getByText("team/release-notes")).toBeTruthy();
  expect(screen.queryByText(/qualified_name/)).toBeNull();
});

it("shows the memory status and scope without requiring a technical disclosure", () => {
  show("memories", {
    scope: "workspace",
    category: "decision",
    status: "expired",
    content: "Review every update.",
  });
  expect(screen.getByText("Expired")).toBeTruthy();
  expect(screen.getByText("Workspace")).toBeTruthy();
});

it("identifies the server transport without printing its URL, headers or authentication material", () => {
  show("mcp", {
    id: "m1",
    enabled: true,
    description: "Project tools",
    connection: {
      transport: "streamable_http",
      url: "https://example.test/private",
      headers: { custom: "sensitive" },
    },
  });
  expect(screen.getByText("Streamable HTTP")).toBeTruthy();
  expect(screen.getByText("Project tools")).toBeTruthy();
  expect(document.body.textContent).not.toContain("sensitive");
  expect(document.body.textContent).not.toContain("private");
});
