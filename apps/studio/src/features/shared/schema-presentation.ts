import { editableSchema, variants, type Schema } from "../../../../../packages/client-core/settings/schema-values";
import { record, text } from "../../../../../packages/client-core/records";
import type { IconName } from "../../../../../packages/design-system/ui";

interface FieldSection {
  title?: string;
  icon?: IconName;
  fields: string[];
}

export function referenceName(raw: unknown) {
  return text(record(raw).$ref).split("/").at(-1);
}

export function scopedWorkspace(schema: Schema) {
  const fields = record(schema.properties);
  return (
    !!fields.workspace_id &&
    Array.isArray(schema.allOf) &&
    schema.allOf.some(
      (rule) => record(record(record(record(rule).if).properties).scope).const === "workspace",
    )
  );
}

export function formSections(
  kind: string | undefined,
  schema: Schema,
  current: Schema,
  discriminator?: string,
): FieldSection[] {
  const props = record(schema.properties);
  const remaining = new Set(Object.keys(props));
  const sections: FieldSection[] = [];
  function group(fields: string[], title?: string, icon?: IconName) {
    const available = fields.filter((key) => remaining.delete(key));
    if (available.length) sections.push({ title, icon, fields: available });
  }
  if (discriminator) remaining.delete(discriminator);
  if (scopedWorkspace(schema) && current.scope !== "workspace" && !current.workspace_id)
    remaining.delete("workspace_id");
  if (
    record(props.network_targets).maxItems === 0 &&
    !(Array.isArray(current.network_targets) && current.network_targets.length)
  )
    remaining.delete("network_targets");

  if (kind === "WorkflowConversion") {
    for (const [key, source] of [
      ["session_id", "conversation"],
      ["through_message_id", "conversation"],
      ["yaml", "yaml"],
      ["document", "graph"],
    ]) {
      if (current.source !== source && !Object.hasOwn(current, key)) remaining.delete(key);
    }
  }
  if (kind === "AgentDefinition") {
    if (current.type === "sub" && !current.extends) remaining.delete("extends");
    group(["name", "type", "extends", "description", "system_prompt"]);
    if (current.type === "sub" && !current.delegation) remaining.delete("delegation");
    group(["model_ref", "permission", "tools", "skills", "delegation"], "Capabilities and access", "puzzle");
  } else if (kind === "WorkflowDocument") {
    group(["schema_version", "id", "version", "entry"]);
    group(["nodes", "output_bindings", "edges", "loops"], "Flow and routing", "graph");
    group(
      ["input_schema", "output_schema", "state_schema", "initial_state", "$defs", "reducers", "display"],
      "Data and state",
      "database",
    );
  } else if (kind === "SkillDefinition") {
    group(["name", "license", "description", "body"]);
    group(["when_to_use", "compatibility", "allowed_tools", "metadata"], "Usage and compatibility", "puzzle");
  } else if (kind === "WorkspaceCreate") {
    group(["root_path", "name", "aliases", "description"]);
  } else if (kind === "MemoryCreate" || kind === "MemoryPatch") {
    group(["content", "category", "never_forget", "status"]);
    group(["scope", "workspace_id", "session_id"], "Storage", "folder");
  } else if (kind === "MemorySearch") {
    group(["query", "mode", "limit", "scope", "workspace_id"]);
  } else if (kind === "StdioConnectionConfig") {
    if (current.execution_mode === "trusted_local" && !Object.hasOwn(current, "workspace_access"))
      remaining.delete("workspace_access");
    if (current.execution_mode === "isolated" && !current.trusted_host) remaining.delete("trusted_host");
    group(["command", "cwd", "args", "env"], "Connection", "plug");
    group(
      ["execution_mode", "trusted_host", "workspace_access", "network_targets"],
      "Execution and access",
      "shield",
    );
  } else if (kind === "HttpConnectionConfig") {
    group(["url", "headers", "auth"], "Connection", "plug");
  } else if (kind === "DelegationPolicy") {
    group(["enabled", "template_refs"]);
  } else if (referenceName(props.write_scope) === "WriteScope" && remaining.has("write_scope")) {
    group([...remaining].filter((key) => !["write_scope", "enabled"].includes(key)));
    group(["write_scope", "enabled"], "Storage", "folder");
  }
  group([...remaining]);
  return sections;
}

const longText = new Set([
  "Content",
  "Instructions",
  "Body",
  "Yaml",
  "Prompt",
  "System prompt",
  "Note",
  "Description",
]);

export function isMultiline(label: string, schema: Schema) {
  return longText.has(label) || text(schema.description).length > 180;
}

export function fieldWidth(
  kind: string | undefined,
  key: string,
  raw: unknown,
  label: string,
  count: number,
) {
  const schema = editableSchema(raw);
  if (count === 1) return "full";
  if (kind === "WorkflowDocument")
    return ["schema_version", "id", "version", "entry"].includes(key) ? "quarter" : "half";
  if (kind === "HttpConnectionConfig" && key === "url") return "half";
  if (kind === "SkillDefinition" && key === "allowed_tools") return "full";
  if (kind === "AgentDefinition" && count === 5 && ["type", "extends"].includes(key)) return "quarter";
  if (key === "write_scope" && referenceName(raw) === "WriteScope") return "half";
  if (
    kind === "StdioConnectionConfig" &&
    count === 4 &&
    ["execution_mode", "trusted_host", "workspace_access"].includes(key)
  )
    return "third";
  if (key === "description" && (kind?.startsWith("McpServer") || kind?.startsWith("Workflow"))) return "half";
  if (["root_path", "query", "url", "env", "headers", "metadata"].includes(key)) return "full";
  if (schema.type === "array")
    return editableSchema(schema.items).type === "string" && !editableSchema(schema.items).enum
      ? "half"
      : "full";
  if (
    isMultiline(label, schema) ||
    schema.type === "object" ||
    schema.properties ||
    variants(schema).length ||
    (!schema.type && !schema.enum && schema.const === undefined)
  )
    return "full";
  return "half";
}

const hints: Record<string, string> = {
  system_prompt: "Describe the role, instructions and limits for this agent.",
  model_ref: "Use the default model",
  tools: "Tool name",
  skills: "Skill name",
  template_refs: "Subagent reference",
  allowed_tools: "Tool name",
  args: "One argument per entry",
  cwd: "Default working directory",
  command: "Executable name or path",
  url: "https://",
  root_path: "Choose or enter a folder path",
  aliases: "Alternative name",
  scopes: "OAuth scope",
  session_id: "Optional session ID",
};
export function fieldHint(key: string, kind?: string) {
  if (key === "body" && kind === "SkillDefinition") return "Write the instructions for this skill.";
  if (key === "content" && kind === "MemoryCreate") return "What should the agent remember?";
  if (key === "description" && kind === "AgentDefinition") return "What should this agent be used for?";
  if (key === "description" && kind === "McpServerCreate") return "What does this server provide?";
  if (key === "description" && kind === "SkillDefinition") return "What should this skill be used for?";
  if (key === "name" && kind === "WorkspaceCreate") return "Use folder name";
  if (key === "name" && kind === "SkillDefinition") return "Lowercase letters, digits and hyphens";
  if (key === "name" && kind === "AgentDefinition") return "Agent name";
  if (key === "name" && kind === "McpServerCreate") return "Server name";
  return Object.hasOwn(hints, key) ? hints[key] : "";
}

export function optionName(value: string) {
  switch (value) {
    case "streamable_http":
      return "Streamable HTTP";
    case "sse":
      return "SSE";
    case "bearer":
      return "Bearer";
    case "oauth2":
      return "OAuth 2.0";
    case "none":
      return "None";
    case "local":
      return "Local folder";
    case "git":
      return "Git repository";
    case "artifact":
      return "Archive";
    default:
      return value;
  }
}

const icons: Record<string, IconName> = {
  type: "users",
  scope: "folder",
  extends: "branch",
  execution_mode: "terminal",
  transport: "plug",
  workspace_access: "shield",
  permission: "shield",
  category: "book",
  source: "key",
  auth: "key",
  kind: "key",
  connection: "plug",
  mode: "search",
  trusted_host: "shield",
  enabled: "success",
};
export function fieldIcon(key: string) {
  return Object.hasOwn(icons, key) ? icons[key] : "settings";
}
