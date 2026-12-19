import { useState, type ReactNode } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { permissionLabels } from "../../../../../packages/client-core/shared/permission-options";
import { optionName } from "./schema-presentation";

function Fact({ label, icon, children }: { label: string; icon: IconName; children: ReactNode }) {
  return (
    <Localized>
      <div>
        <dt>
          <Glyph name={icon} size={15} />
          {label}
        </dt>
        <dd>{children}</dd>
      </div>
    </Localized>
  );
}

function References({ values }: { values: unknown }) {
  const [expanded, setExpanded] = useState(false);
  const t = useTranslation();
  const names = Array.isArray(values) ? values.filter((entry) => typeof entry === "string") : [];
  if (!names.length)
    return <span className="muted">{Array.isArray(values) ? t("None") : t("Not specified")}</span>;
  const limit = 6;
  return (
    <>
      <span className="resource-names" data-no-i18n>
        {(expanded ? names : names.slice(0, limit)).map((name, index) => (
          <code key={index}>{name}</code>
        ))}
      </span>
      {names.length > limit && (
        <button
          type="button"
          className="text-link"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? t("Show less") : t("Show all") + " (" + names.length + ")"}
        </button>
      )}
    </>
  );
}

export function AgentFacts({ row }: { row: RecordValue }) {
  const definition = record(row.definition);
  const delegation = record(definition.delegation);
  const permission = text(definition.permission);
  const model = text(definition.model_ref);
  return (
    <dl className="resource-facts">
      <Fact icon="users" label="Type">
        {definition.type === "main" ? "Main agent" : definition.type === "sub" ? "Subagent" : "Not specified"}
      </Fact>
      <Fact icon="shield" label="Permission ceiling">
        {permissionLabels[permission] || permission || "Inherited"}
      </Fact>
      <Fact icon="cpu" label="Model">
        {model ? <span data-no-i18n>{model}</span> : definition.extends ? "Inherited" : "Use default model"}
      </Fact>
      <Fact icon="puzzle" label="Effective tools">
        <References values={row.effective_tools} />
      </Fact>
      <Fact icon="book" label="Skills">
        {Array.isArray(definition.skills) && definition.skills.includes("*") ? (
          "All available skills"
        ) : (
          <References values={definition.skills} />
        )}
      </Fact>
      {definition.type === "main" && (
        <Fact icon="branch" label="Delegation">
          {delegation.enabled === true
            ? "Enabled"
            : definition.extends && !definition.delegation
              ? "Inherited"
              : "Disabled"}
        </Fact>
      )}
      {Array.isArray(delegation.template_refs) && delegation.template_refs.length > 0 && (
        <Fact icon="users" label="Template refs">
          <References values={delegation.template_refs} />
        </Fact>
      )}
    </dl>
  );
}

export function SkillFacts({ definition }: { definition: RecordValue }) {
  const usage = text(definition.when_to_use);
  const license = text(definition.license);
  const compatibility = text(definition.compatibility);
  if (!usage && !license && !compatibility && !Array.isArray(definition.allowed_tools)) return null;
  return (
    <dl className="resource-facts">
      {usage && (
        <Fact icon="goal" label="When to use">
          <span data-no-i18n>{usage}</span>
        </Fact>
      )}
      {Array.isArray(definition.allowed_tools) && (
        <Fact icon="puzzle" label="Allowed tools">
          <References values={definition.allowed_tools} />
        </Fact>
      )}
      {compatibility && (
        <Fact icon="plug" label="Compatibility">
          <span data-no-i18n>{compatibility}</span>
        </Fact>
      )}
      {license && (
        <Fact icon="file" label="License">
          <span data-no-i18n>{license}</span>
        </Fact>
      )}
    </dl>
  );
}

export function MemoryFacts({ row }: { row: RecordValue }) {
  const status = text(row.status);
  return (
    <dl className="resource-facts">
      <Fact icon="book" label="Category">
        {text(row.category)}
      </Fact>
      <Fact icon="folder" label="Scope">
        {row.scope === "workspace" ? "Workspace" : row.scope === "user" ? "User" : "Not specified"}
      </Fact>
      <Fact icon="activity" label="Status">
        {status === "expired"
          ? "Expired"
          : status === "active"
            ? "Active"
            : status === "superseded"
              ? "Superseded"
              : status}
      </Fact>
      <Fact icon="brain" label="Never forget">
        {row.never_forget === true ? "Enabled" : "Disabled"}
      </Fact>
    </dl>
  );
}

export function PluginFacts({ row }: { row: RecordValue }) {
  const components = records(row.components);
  return (
    <Localized>
      <dl className="resource-facts">
        <Fact icon="activity" label="Status">
          {text(row.status)}
        </Fact>
        <Fact icon="history" label="Version">
          <span data-no-i18n>{text(row.package_version)}</span>
        </Fact>
        <Fact icon="puzzle" label="Installed components">
          <References values={components.map((item) => text(item.qualified_name)).filter(Boolean)} />
        </Fact>
      </dl>
    </Localized>
  );
}

export function ServerFacts({ server }: { server: RecordValue }) {
  const connection = record(server.connection);
  const method = text(record(connection.auth).type);
  const transport = text(connection.transport);
  if (!transport) return null;
  return (
    <>
      {!!server.description && <p data-no-i18n>{text(server.description)}</p>}
      <dl className="resource-facts">
        <Fact icon="plug" label="Transport">
          {optionName(transport)}
        </Fact>
        {transport === "stdio" && (
          <Fact icon="terminal" label="Execution mode">
            {connection.execution_mode === "isolated"
              ? "Isolated"
              : connection.execution_mode === "trusted_local"
                ? "Trusted local"
                : "Not specified"}
          </Fact>
        )}
        {method && (
          <Fact icon="key" label="Auth">
            {optionName(method)}
          </Fact>
        )}
        {typeof server.enabled === "boolean" && (
          <Fact icon="activity" label="Activation">
            {server.enabled ? "Enabled" : "Disabled"}
          </Fact>
        )}
      </dl>
    </>
  );
}
