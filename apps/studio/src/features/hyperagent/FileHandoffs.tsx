import { useEffect, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { MenuSelect, type MenuOption } from "../shared/MenuSelect";
import type { HyperFileHandoff } from "../../../../../packages/client-sdk/generated/models/HyperFileHandoff";

export type FileDraft = HyperFileHandoff & {
  key: string;
  sourceLabel?: string;
  targetLabel?: string;
};

export function fileDrafts(value: unknown): FileDraft[] {
  return records(value).map((row) => ({
    key: text(row.key) || crypto.randomUUID(),
    producer_workspace_id: text(row.producer_workspace_id),
    recipient_workspace_id: text(row.recipient_workspace_id),
    path: text(row.path),
    required_result: text(row.required_result),
    sourceLabel: text(row.sourceLabel),
    targetLabel: text(row.targetLabel),
  }));
}

export function completeFiles(files: FileDraft[]): boolean {
  const pairs = new Map<string, Set<string>>();
  for (const file of files) {
    const from = file.producer_workspace_id,
      to = file.recipient_workspace_id;
    if (
      !from ||
      !to ||
      from === to ||
      !file.path.trim() ||
      /[\\:\0]/.test(file.path) ||
      file.path
        .split("/")
        .some((part) => ["", ".", "..", ".git"].includes(part.toLowerCase()))
    )
      return false;
    const pair = JSON.stringify([from, to]),
      purpose = file.required_result?.trim() || "";
    const used = pairs.get(pair) ?? new Set<string>();
    if (used.has(purpose) || used.has("") || (!purpose && used.size > 0))
      return false;
    used.add(purpose);
    pairs.set(pair, used);
  }
  return true;
}

export function FileHandoffEditor({
  files,
  change,
  disabled,
}: {
  files: FileDraft[];
  change: (rules: FileDraft[]) => void;
  disabled: boolean;
}) {
  const { api } = useClient(),
    t = useTranslation();
  const [query, setQuery] = useState<string | null>(null);
  const [pages, setPages] = useState<string[]>([]);
  const options = {
    query: {
      limit: 50,
      ...(query && { query }),
      ...(pages.length && { cursor: pages.at(-1)! }),
    },
  };
  const page = useQuery("listHyperWorkspaces", options, query !== null);
  const pageKey = api.key("listHyperWorkspaces", options);
  useEffect(
    () => () => api.evict("listHyperWorkspaces", options),
    [api, pageKey],
  );
  const workspaces: MenuOption[] = page.rows.map((row) => ({
    value: text(row.id),
    label: text(row.name),
    description: text(row.root_path),
  }));
  function search(value: string) {
    setQuery(value.slice(0, 512));
    setPages([]);
  }
  const navigation =
    pages.length || page.row.next_cursor ? (
      <div className="hyper-page-links">
        {pages.length > 0 && (
          <Button type="button" onClick={() => setPages(pages.slice(0, -1))}>
            Previous page
          </Button>
        )}
        {page.row.next_cursor ? (
          <Button
            type="button"
            onClick={() => setPages([...pages, text(page.row.next_cursor)])}
          >
            Next page
          </Button>
        ) : null}
      </div>
    ) : undefined;
  function edit(key: string, patch: Partial<FileDraft>) {
    change(
      files.map((item) => (item.key === key ? { ...item, ...patch } : item)),
    );
  }
  return (
    <fieldset className="hyper-file-handoffs" disabled={disabled}>
      <legend>{t("Files to deliver")}</legend>
      {page.error && (
        <div role="alert">
          {page.error.message}{" "}
          <Button
            type="button"
            onClick={() => {
              void page.reload().catch(() => {});
            }}
          >
            Retry
          </Button>
        </div>
      )}
      {files.map((file) => (
        <div className="hyper-file-rule" key={file.key}>
          <MenuSelect
            label="Source workspace"
            onOpen={() => search("")}
            onSearchChange={search}
            footer={navigation}
            triggerLabel={file.sourceLabel || undefined}
            icon="folder"
            searchLabel="Search workspaces"
            disabled={disabled}
            value={file.producer_workspace_id}
            options={workspaces.filter(
              (w) => w.value !== file.recipient_workspace_id,
            )}
            onChange={(value) =>
              edit(file.key, {
                producer_workspace_id: value,
                sourceLabel: workspaces.find((w) => w.value === value)?.label,
              })
            }
          />
          <span aria-hidden="true" className="hyper-file-direction">
            <Glyph name="right" size={14} />
          </span>
          <MenuSelect
            label="Receiving workspace"
            onOpen={() => search("")}
            onSearchChange={search}
            footer={navigation}
            triggerLabel={file.targetLabel || undefined}
            icon="folder"
            searchLabel="Search workspaces"
            disabled={disabled}
            value={file.recipient_workspace_id}
            options={workspaces.filter(
              (w) => w.value !== file.producer_workspace_id,
            )}
            onChange={(value) =>
              edit(file.key, {
                recipient_workspace_id: value,
                targetLabel: workspaces.find((w) => w.value === value)?.label,
              })
            }
          />
          <IconButton
            type="button"
            icon="close"
            label="Remove file designation"
            onClick={() =>
              change(files.filter((item) => item.key !== file.key))
            }
          />
          <input
            value={file.path}
            spellCheck={false}
            aria-label={t("Relative file path")}
            placeholder={t("Relative file path")}
            onChange={(e) => edit(file.key, { path: e.target.value })}
          />
          <input
            value={file.required_result || ""}
            aria-label={t("Required result (optional)")}
            placeholder={t("Required result (optional)")}
            onChange={(e) =>
              edit(file.key, { required_result: e.target.value })
            }
          />
        </div>
      ))}
    </fieldset>
  );
}

function RecordedFile({
  file,
  goal,
  epoch,
}: {
  file: RecordValue;
  goal: string;
  epoch: string;
}) {
  const { api } = useClient(),
    t = useTranslation(),
    [pending, setPending] = useState(false),
    [error, setError] = useState("");
  const [requestKey] = useState(() => crypto.randomUUID());
  async function withdraw() {
    setPending(true);
    setError("");
    try {
      await api.mutate("withdrawHyperFileHandoff", {
        path: { objective_id: goal, rule_id: text(file.id) },
        headers: {
          "If-Match": '"' + file.version + '"',
          "Idempotency-Key": requestKey,
        },
        body: { database_epoch: epoch },
      });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setPending(false);
    }
  }
  return (
    <li>
      <div>
        <code data-no-i18n>{text(file.path)}</code>
        {file.required_result ? (
          <span data-no-i18n>{text(file.required_result)}</span>
        ) : null}
        <small data-no-i18n>
          {text(file.producer_name) || text(file.producer_workspace_id)} →{" "}
          {text(file.recipient_name) || text(file.recipient_workspace_id)}
        </small>
      </div>
      {file.status === "superseded" ? (
        <small>{t("Earlier designation")}</small>
      ) : file.status === "revoked" ? (
        <small>{t("Access withdrawn")}</small>
      ) : (
        <Button
          type="button"
          disabled={pending}
          onClick={() => void withdraw()}
        >
          Withdraw access
        </Button>
      )}
      {error && <small role="alert">{error}</small>}
    </li>
  );
}

export function RecordedFiles({
  value,
  goal,
  epoch,
}: {
  value: unknown;
  goal: string;
  epoch: string;
}) {
  const files = records(value);
  const t = useTranslation();
  return files.length ? (
    <section className="hyper-handoff-summary" aria-label={t("File handoffs")}>
    <h4>{t("File handoffs")}</h4>
    <ul className="hyper-recorded-files">
      {files.map((file) => (
        <RecordedFile
          key={text(file.id) + String(file.version)}
          file={file}
          goal={goal}
          epoch={epoch}
        />
      ))}
    </ul>
    </section>
  ) : null;
}
