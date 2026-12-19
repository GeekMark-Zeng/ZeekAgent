import { useClient } from "../../state/client-context";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";

export function WorkingCopyNotice({
  copyId,
  copy,
  error,
}: {
  copyId: string;
  copy: RecordValue;
  error?: Error;
}) {
  const { api, notice, openAction } = useClient();
  if (!copyId || (!error && (!copy.status || copy.status === "ready")))
    return null;
  const blocked =
    !!error || ["failed", "unavailable"].includes(text(copy.status));
  const title = error
    ? "Unable to read workspace preparation"
    : blocked
      ? "Workspace preparation failed"
      : "Preparing workspace";
  return (
    <Localized>
      <section
        className={`working-copy-notice ${blocked ? "blocked" : ""}`}
        role={blocked ? "alert" : "status"}
      >
        <div className="working-copy-notice-heading">
          <Glyph name={blocked ? "warning" : "folder"} size={18} />
          <strong>{title}</strong>
          <IconButton
            icon="refresh"
            label="Refresh workspace preparation"
            onClick={() =>
              void api
                .read("getWorkingCopy", { path: { copy_id: copyId } }, true)
                .catch((error) => notice(error.message))
            }
          />
        </div>
        <p>
          {blocked
            ? "The reply cannot start until the workspace is ready. Check that the project folder still exists and is accessible."
            : "The reply is queued while CoreService records the workspace baseline."}
        </p>
        {error && <p data-no-i18n>{error.message}</p>}
        {records(copy.diagnostics).map((diagnostic, index) => (
          <p className="small" data-no-i18n key={`${diagnostic.code}:${index}`}>
            {text(diagnostic.message)}
          </p>
        ))}
        {!!copy.job_id && (
          <Button
            icon="activity"
            onClick={() =>
              openAction({
                operation: "getJob",
                options: { path: { job_id: text(copy.job_id) } },
              })
            }
          >
            View preparation job
          </Button>
        )}
        {blocked && (
          <p className="muted small">
            After fixing the cause, resume the preparation job explicitly. You
            can also open an existing folder for a new session.
          </p>
        )}
      </section>
    </Localized>
  );
}
