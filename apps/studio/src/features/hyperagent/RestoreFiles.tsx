import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { items, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";

type FileScope = { objective_id: string; task_id: string };

const results: Record<string, string> = {
  matches: "Matches the recorded version",
  changed: "Changed since the recorded version",
  missing: "Recorded file is missing",
  unavailable: "Current file could not be verified",
};

function FileRow({ scope, file }: { scope: FileScope; file: RecordValue }) {
  const t = useTranslation();
  const { api } = useClient();
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState("");
  async function check() {
    if (checking) return;
    setChecking(true);
    setResult("");
    const options = { path: scope, query: { file_id: text(file.id) } };
    try {
      const response = items(await api.read("listHyperRestoreFiles", options, true));
      const checked = response.find((row) => row.id === file.id);
      setResult(results[text(checked?.current_state)] || results.unavailable);
    } catch {
      setResult(results.unavailable);
    } finally {
      api.evict("listHyperRestoreFiles", options);
      setChecking(false);
    }
  }
  return (
    <li className="hyper-restore-file">
      <details>
        <summary>
          <code data-no-i18n>{text(file.path)}</code>
        </summary>
        <dl>
          {(["backup", "last_known"] as const).map((key) => {
            const version = record(file[key]);
            return (
              <div key={key}>
                <dt>{t(key === "backup" ? "At backup" : "Before restore")}</dt>
                <dd>
                  {file[key] ? (
                    <>
                      {version.digest ? (
                        <code data-no-i18n>{text(version.digest)}</code>
                      ) : (
                        t("Recorded deletion")
                      )}
                      <code data-no-i18n>{text(version.receipt_id)}</code>
                    </>
                  ) : (
                    t("No matching record")
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
      </details>
      <Button icon="check" iconOnly={false} disabled={checking} onClick={() => void check()}>
        Check current file
      </Button>
      {result && <p role="status">{t(result)}</p>}
    </li>
  );
}

function FileList({ scope }: { scope: FileScope }) {
  const page = useCoordinationPage("listHyperRestoreFiles", {}, scope);
  return (
    <>
      <PageMessage page={page} empty="No matching record" />
      <ul>
        {page.rows.map((file) => (
          <FileRow key={text(file.id)} scope={scope} file={file} />
        ))}
      </ul>
      <Pager page={page} />
    </>
  );
}

export function RestoreFiles({ scope, count }: { scope: FileScope; count: number }) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <div className="hyper-restore-files">
      <button
        type="button"
        className="hyper-restore-task"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        {t("Recorded files")} <small>{count}</small>
      </button>
      {open && <FileList scope={scope} />}
    </div>
  );
}
