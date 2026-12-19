import { Localized } from "../../../../../packages/design-system/i18n";
import { Field } from "../../../../../packages/design-system/ui";
import { ProviderSelect } from "./ProviderSelect";

export interface ProviderAuthDraft {
  mode: "keep" | "key" | "env" | "reference" | "none";
  secret: string;
  envVar: string;
  reference: string;
}

export function ProviderAuthentication({
  value,
  onChange,
  allowKeep = false,
}: {
  value: ProviderAuthDraft;
  onChange: (value: ProviderAuthDraft) => void;
  allowKeep?: boolean;
}) {
  return (
    <Localized>
      <div className="provider-authentication">
        <Field label="Authentication">
          <ProviderSelect
            label="Authentication"
            icon="key"
            value={value.mode}
            options={[
              ...(allowKeep
                ? [{ value: "keep", label: "Keep current credential" }]
                : []),
              { value: "key", label: "API Key" },
              { value: "env", label: "Environment variable" },
              { value: "reference", label: "Existing credential" },
              { value: "none", label: "No authentication" },
            ]}
            onChange={(mode) =>
              onChange({
                ...value,
                mode: mode as ProviderAuthDraft["mode"],
                secret: "",
              })
            }
          />
        </Field>
        {value.mode === "keep" && (
          <p className="muted small">
            The saved key is not displayed. Choose API Key to replace it.
          </p>
        )}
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
