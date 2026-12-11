import { useEffect, useMemo, useRef, useState } from "react";
import type { RequestOptions } from "../../bridge/channel-client";
import type { Schemas } from "../../contracts/models";
import { highlightCode, languageForPath } from "../../code-format";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { DeliveredFilePreview } from "../conversation/DeliveredFilePreview";
import { usePanelVisible } from "../docking/panel-visibility";
import { unifiedDiffLines } from "./unified-diff";
import { ChangeTextViewer } from "./ChangeTextViewer";
import type { ChangeSource } from "./use-change-overview";
import "../conversation/execution-delivery.css";

const omissions: Record<string, string> = {
  binary: "Binary content has no text diff.",
  size_limit: "This file is too large for an inline diff.",
  line_limit: "This file has too many lines for an inline diff.",
  comparison_limit: "This comparison is too large for an inline diff.",
  metadata_only: "Only file metadata changed; there is no text diff.",
  snapshot_unavailable:
    "The recorded snapshot is unavailable. The change is still listed.",
  intervening_changes:
    "Other edits occurred between recorded writes. Compare the saved snapshots separately.",
  conflict:
    "This file has unresolved Git conflicts. Resolve them in your Git tools.",
};

export function FileChangeDetails({
  source,
  identifier,
  file,
  revision,
  deliveryMessageId,
  checkpointId,
  observation,
  refreshing,
  onRefresh,
}: {
  source: ChangeSource;
  identifier: string;
  file: RecordValue;
  revision?: string;
  deliveryMessageId?: string;
  checkpointId?: string;
  observation: unknown;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const { api, connected, endpoint } = useClient();
  const visible = usePanelVisible();
  const t = useTranslation();
  const path = text(file.path);
  const area = text(file.area);
  const revalidated = !!deliveryMessageId && file.revalidated === true;
  const operation =
    source === "git" ? "getWorkspaceGitDiff" : "getRunChangeDiff";
  const options = useMemo<RequestOptions>(
    () => ({
      path: { [source === "git" ? "workspace_id" : "run_id"]: identifier },
      query: {
        path,
        view: revalidated ? "after" : "diff",
        ...(checkpointId
          ? { checkpoint_id: checkpointId }
          : deliveryMessageId
            ? { delivery_message_id: deliveryMessageId }
            : { revision }),
        ...(source === "git" ? { area } : {}),
      },
    }),
    [source, identifier, path, revision, deliveryMessageId, checkpointId, area, revalidated],
  );
  const key = `${endpoint}:${api.key(operation, options)}`;
  const [result, setResult] = useState<{
    key: string;
    observation: unknown;
    error?: string;
  }>();
  const [snapshots, setSnapshots] = useState(false);
  const requested = useRef<{ key: string; observation: unknown }>(undefined);
  const query = useQuery(
    operation,
    options,
    visible && connected && !refreshing,
  );
  // Run after the query has unsubscribed. A hidden panel still owns its preview.
  useEffect(
    () => () => api.evictAfterRead(operation, options),
    [api, key, operation, options],
  );
  useEffect(() => {
    if (!visible || !connected || refreshing) return;
    let disposed = false;
    const unchanged =
      requested.current?.key === key &&
      requested.current.observation === observation;
    requested.current = { key, observation };
    void api
      .read(
        operation,
        options,
        !unchanged && api.snapshot(api.key(operation, options)).loaded,
      )
      .then((value) => {
        if (
          !disposed &&
          api.snapshot(api.key(operation, options)).data === value
        ) {
          setResult({ key, observation });
        }
      })
      .catch((failure) => {
        if (!disposed)
          setResult({
            key,
            observation,
            error: failure instanceof Error ? failure.message : String(failure),
          });
      });
    return () => {
      disposed = true;
    };
  }, [
    api,
    connected,
    visible,
    key,
    operation,
    options,
    observation,
    refreshing,
  ]);
  const current =
    result?.key === key && result.observation === observation
      ? result
      : undefined;
  const data =
    current && query.loaded && !query.loading && !refreshing
      ? query.row
      : undefined;
  const error = current && (query.error?.message || current.error);
  const diff = text(data?.diff);
  const lines = unifiedDiffLines(diff);
  const reason = text(data?.omitted_reason) || (data?.binary ? "binary" : "");
  const snapshotFile =
    (checkpointId || deliveryMessageId) && data
      ? {
          ...file,
          before_artifact_id: data.before_artifact_id,
          after_artifact_id: data.after_artifact_id,
        }
      : file;
  return (
    <section className="change-details" aria-label={t("File diff")}>
      <header className="diff-header">
        <Glyph name="file" size={15} />
        <span data-no-i18n>{path}</span>
        {revalidated && <small>{t("Reverified without changes")}</small>}
      </header>
      {error ? (
        <div className="change-preview-notice" role="alert">
          <p>{t(error)}</p>
          <Button onClick={onRefresh}>
            {t(
              deliveryMessageId || checkpointId
                ? "Retry"
                : "Reload change list",
            )}
          </Button>
        </div>
      ) : !data ? (
        <p className="change-preview-notice" role="status">
          {t("Loading diff…")}
        </p>
      ) : (
        <>
          {reason && (
            <p className="change-preview-notice" role="status">
              {t(omissions[reason] || "No text preview available.")}
            </p>
          )}
          {source === "agent" &&
            !!reason &&
            reason !== "metadata_only" &&
            reason !== "snapshot_unavailable" &&
            (!!snapshotFile.before_artifact_id ||
              !!snapshotFile.after_artifact_id) && (
              <Button onClick={() => setSnapshots(true)}>
                {t("Inspect recorded files")}
              </Button>
            )}
          {data.page ? (
            <ChangeTextViewer
              key={(data.page as Schemas["ChangeTextPage"]).document_id}
              first={data.page as Schemas["ChangeTextPage"]}
              contentOnly={revalidated}
              operation={operation}
              options={options}
              onRefresh={onRefresh}
            />
          ) : diff ? (
            <div className="diff-code" data-no-i18n>
              {lines.map(({ content, kind, number }, index) => (
                <div className={`code-line ${kind}`} key={index}>
                  <span className="line-number">{number ?? ""}</span>
                  <code
                    className="hljs"
                    dangerouslySetInnerHTML={{
                      __html: highlightCode(
                        content,
                        kind === "context"
                          ? "plaintext"
                          : languageForPath(path),
                      ),
                    }}
                  />
                </div>
              ))}
            </div>
          ) : (
            !reason && (
              <p className="change-preview-notice">
                {t("No text preview available.")}
              </p>
            )
          )}
          {!!data.truncated && (
            <p className="change-preview-notice">
              {t("The diff preview is truncated.")}
            </p>
          )}
        </>
      )}
      {snapshots && (
        <DeliveredFilePreview
          file={snapshotFile}
          onClose={() => setSnapshots(false)}
        />
      )}
    </section>
  );
}
