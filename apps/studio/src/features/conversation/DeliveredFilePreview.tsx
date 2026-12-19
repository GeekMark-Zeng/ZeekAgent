import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { downloadFile, request } from "../../../../../packages/desktop-bridge/channel-client";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, IconButton } from "../../../../../packages/design-system/ui";
import { useModalFocus } from "../shared/use-modal-focus";

function SnapshotSide({
  id,
  label,
  path,
}: {
  id: string;
  label: string;
  path: string;
}) {
  const t = useTranslation();
  const { notice } = useClient();
  const [content, setContent] = useState<string>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    if (!id) {
      setLoading(false);
      return;
    }
    let disposed = false;
    void (async () => {
      const meta = record(
        (await request("getArtifact", { path: { artifact_id: id } })).data,
      );
      if (number(meta.byte_length) > 262144) return;
      const response = await request("getArtifactContent", {
        path: { artifact_id: id },
      });
      if (disposed || !response.body_base64) return;
      const bytes = Uint8Array.from(atob(response.body_base64), (value) =>
        value.charCodeAt(0),
      );
      if (bytes.includes(0)) return;
      const value = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      if (!disposed) setContent(value);
    })()
      .catch((failure) => {
        if (!disposed)
          setError(
            failure instanceof Error ? failure.message : String(failure),
          );
      })
      .finally(() => {
        if (!disposed) setLoading(false);
      });
    return () => {
      disposed = true;
    };
  }, [id]);
  return (
    <section className="delivered-snapshot-side">
      <header>
        <strong>{t(label)}</strong>
        {id && (
          <Button
            icon="download"
            onClick={() =>
              void downloadFile(id, path.split("/").at(-1) || "artifact").catch(
                (failure) => notice(String(failure)),
              )
            }
          >
            {t("Download")}
          </Button>
        )}
      </header>
      {loading ? (
        <p className="muted">{t("Loading…")}</p>
      ) : error ? (
        <p role="alert">{error}</p>
      ) : !id ? (
        <p className="muted">{t("No file snapshot on this side.")}</p>
      ) : content === undefined ? (
        <p className="muted">
          {t("Preview unavailable. Download the recorded file to inspect it.")}
        </p>
      ) : (
        <pre translate="no" data-no-i18n>
          <code>{content}</code>
        </pre>
      )}
    </section>
  );
}

export function DeliveredFilePreview({
  file,
  onClose,
}: {
  file: RecordValue;
  onClose: () => void;
}) {
  const t = useTranslation();
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, onClose);
  return createPortal(
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        ref={panel}
        className="modal delivered-file-preview"
        role="dialog"
        aria-modal="true"
        aria-label={t("Recorded file change")}
      >
        <header>
          <div>
            <h2>{t("Recorded file change")}</h2>
            <p className="delivered-preview-path" data-no-i18n>
              {text(file.path)}
            </p>
          </div>
          <IconButton
            icon="close"
            label={t("Close dialog")}
            onClick={onClose}
          />
        </header>
        <div className="modal-body">
          <p className="muted small">
            {t(
              "These snapshots belong to this execution; later file edits do not change them.",
            )}
          </p>
          {file.continuous === false && (
            <p role="status">
              {t(
                "Other changes occurred between these recorded writes. Review both snapshots before comparing.",
              )}
            </p>
          )}
          <div className="delivered-snapshots">
            <SnapshotSide
              id={text(file.before_artifact_id)}
              label="Before"
              path={text(file.path)}
            />
            <SnapshotSide
              id={text(file.after_artifact_id)}
              label="After"
              path={text(file.path)}
            />
          </div>
        </div>
      </section>
    </div>,
    document.body,
  );
}
