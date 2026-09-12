import { Localized } from "../../i18n";
import { Field } from "../../ui";

export interface ProviderAuthDraft {
  mode: "key" | "env" | "reference" | "none";
  secret: string;
  envVar: string;
  reference: string;
}

export function ProviderAuthentication({
  value,
  onChange,
}: {
  value: ProviderAuthDraft;
  onChange: (value: ProviderAuthDraft) => void;
}) {
  return (
    <Localized>
      <div className="provider-authentication">
        <Field label="Authentication">
          <select
            value={value.mode}
            onChange={(event) =>
              onChange({
                ...value,
                mode: event.target.value as ProviderAuthDraft["mode"],
                secret: "",
              })
            }
          >
            <option value="key">API Key</option>
            <option value="env">Environment variable</option>
            <option value="reference">Existing credential</option>
            <option value="none">No authentication</option>
          </select>
        </Field>
        {value.mode === "key" && (
          <>
            <Field label="API Key">
              <input
                type="password"
                value={value.secret}
                required
                autoComplete="new-password"
                spellCheck={false}
                placeholder="Paste your API key"
                onChange={(event) =>
                  onChange({ ...value, secret: event.target.value })
                }
              />
            </Field>
            <p className="muted small">
              CoreService encrypts the key using the system keyring. Provider
              configuration stores only its reference.
            </p>
          </>
        )}
        {value.mode === "env" && (
          <>
            <Field label="Environment variable name">
              <input
                value={value.envVar}
                required
                pattern="[A-Za-z_][A-Za-z0-9_]*"
                autoComplete="off"
                spellCheck={false}
                placeholder="OPENAI_API_KEY"
                onChange={(event) =>
                  onChange({ ...value, envVar: event.target.value })
                }
              />
            </Field>
            <p className="muted small">
              The variable must exist in the CoreService process environment.
              Only its name is saved.
            </p>
          </>
        )}
        {value.mode === "reference" && (
          <Field label="Credential reference">
            <input
              value={value.reference}
              required
              autoComplete="off"
              spellCheck={false}
              placeholder="Credential ID"
              onChange={(event) =>
                onChange({ ...value, reference: event.target.value })
              }
            />
          </Field>
        )}
        {value.mode === "none" && (
          <p className="muted small">
            Use for local or other endpoints that do not require an API key.
          </p>
        )}
      </div>
    </Localized>
  );
}
