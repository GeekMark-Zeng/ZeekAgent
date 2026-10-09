import { useEffect, useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  text,
  record,
  number,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { request, downloadFile } from "../../bridge/channel-client";
import { Badge, Button, Glyph, IconButton } from "../../ui";
import { highlightCode, languageForPath } from "../../code-format";
import { Localized } from "../../i18n";
import { OperationMenu } from "../shared/OperationMenu";
import { applyRequest } from "./change-requests";
import { unifiedDiffLines } from "./unified-diff";
import { WorkingCopyNotice } from "./WorkingCopyNotice";
import "./changes-panel.css";
export function ChangesPanel({ session }: { session: RecordValue }) {
  const copyId = text(session.working_copy_id);
  const { api, notice, openAction } = useClient();
  const copy = useQuery(
    "getWorkingCopy",
    { path: { copy_id: copyId } },
    !!copyId,
  );
  const proposals = useQuery(
    "listChangeSets",
    { path: { copy_id: copyId } },
    !!copyId && copy.row.status === "ready",
  );
  const [selection, setSelection] = useState("");
  const [fileId, setFileId] = useState("");
  const [review, setReview] = useState(false);
  const [diff, setDiff] = useState("");
  const [busy, setBusy] = useState(false);
  const direct = copy.row.storage_mode === "workspace";
  const latest = proposals.rows.at(-1);
  const proposalId = selection || text(latest?.id);
  const proposal = useQuery(
    "getChangeSet",
    { path: { changeset_id: proposalId } },
    !!proposalId,
  );
  const files = useQuery(
    "listChangeFiles",
    { path: { changeset_id: proposalId } },
    !!proposalId,
  );
  const selected =
    files.rows.find((file) => file.id === fileId) || files.rows[0];
  useEffect(() => {
    setSelection("");
    setFileId("");
    setReview(false);
  }, [copyId]);
  useEffect(() => {
    setDiff("");
    const artifactId = text(selected?.diff_artifact_id);
    if (!artifactId) return;
    let disposed = false;
    void request("getArtifactContent", { path: { artifact_id: artifactId } })
      .then((response) => {
        if (!disposed && response.body_base64) {
          const bytes = Uint8Array.from(atob(response.body_base64), (c) =>
            c.charCodeAt(0),
          );
          setDiff(new TextDecoder().decode(bytes));
        }
      })
      .catch((error) => notice(error.message));
    return () => {
      disposed = true;
    };
  }, [selected?.diff_artifact_id]);
  const decide = async (decision: string, all = false) => {
    setBusy(true);
    try {
      const response = await request("decideChanges", {
        path: { changeset_id: proposalId },
        headers: versionHeaders(proposal.row, proposal.response?.headers.etag),
        body: {
          expected_version: proposal.row.version,
          changeset_digest: proposal.row.digest,
          decision,
          selection: all ? { all: true } : { file_ids: [selected?.id] },
        },
      });
      api.set(
        "getChangeSet",
        { path: { changeset_id: proposalId } },
        response.data,
      );
      api.refresh("listChangeFiles");
      api.refresh("listChangeSets");
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const capture = () =>
    openAction({
      operation: "createChangeSet",
      options: {
        path: { copy_id: copyId },
        headers: versionHeaders(copy.row, copy.response?.headers.etag),
      },
      initial: {},
    });
  if (!copyId)
    return (
      <Localized>
        <div className="inspector-scroll">
          <h3>No workspace</h3>
          <p className="muted small">
            This session has no workspace or file changes.
          </p>
        </div>
      </Localized>
    );
  if (copy.row.status !== "ready" || copy.error)
    return (
      <div className="inspector-scroll">
        <WorkingCopyNotice copyId={copyId} copy={copy.row} error={copy.error} />
      </div>
    );
  return (
    <Localized>
      <section className="changes-panel">
        <header className="changes-panel-header">
          <div className="changes-panel-heading">
            <div className="changes-panel-title">
              <h3>{direct ? "Workspace changes" : "Historical task files"}</h3>
              <Badge>{files.rows.length}</Badge>
            </div>
            {direct && <p>Files are saved directly to the workspace.</p>}
          </div>
          <div className="changes-panel-actions">
            <IconButton
              icon="refresh"
              label="Capture changes"
              disabled={!copy.loaded}
              onClick={capture}
            />
            {!direct && (
              <OperationMenu
                groups={["Changes"]}
                scope={{
                  copy_id: copyId,
                  changeset_id: proposalId,
                  workspace_id: text(session.workspace_id),
                }}
              />
            )}
          </div>
        </header>
        {proposals.rows.length > 1 && (
          <select
            className="changes-panel-history"
            aria-label="Change proposal"
            value={proposalId}
            onChange={(e) => {
              setSelection(e.target.value);
              setFileId("");
            }}
          >
            {proposals.rows.map((p) => (
              <option key={text(p.id)} value={text(p.id)}>
                {text(p.created_at)} · {text(p.status)}
              </option>
            ))}
          </select>
        )}
        <div className="change-list">
          {files.rows.map((file) => (
            <button
              key={text(file.id)}
              className={selected?.id === file.id ? "selected" : ""}
              onClick={() => setFileId(text(file.id))}
            >
              <Glyph name="file" size={16} />
              <span>{text(file.path).split("/").pop()}</span>
              {direct ? (
                <Badge>Recorded</Badge>
              ) : file.applied ? (
                <Badge tone="green">Applied</Badge>
              ) : (
                <Badge>{text(file.decision, "pending")}</Badge>
              )}
            </button>
          ))}
        </div>
        {selected ? (
          <>
            <div className="diff-header">
              <Glyph name="file" size={15} />
              <span>{text(selected.path)}</span>
              <Badge>{text(selected.kind)}</Badge>
            </div>
            <div className="diff-code" aria-label="File diff">
              {diff ? (
                unifiedDiffLines(diff).map(
                  ({ content: line, kind, number: lineNumber }, index) => {
                    return (
                      <div className={`code-line ${kind}`} key={index}>
                        <span className="line-number">{lineNumber ?? ""}</span>
                        <code
                          className="hljs"
                          dangerouslySetInnerHTML={{
                            __html: highlightCode(
                              line,
                              kind === "context"
                                ? "plaintext"
                                : languageForPath(text(selected.path)),
                            ),
                          }}
                        />
                      </div>
                    );
                  },
                )
              ) : (
                <div className="empty">
                  <p>
                    {selected.binary
                      ? "Binary file"
                      : "No text preview available."}
                  </p>
                  <p>{text(selected.diff_omitted_reason)}</p>
                  {[selected.before_artifact_id, selected.after_artifact_id]
                    .filter(Boolean)
                    .map((id, index) => (
                      <Button
                        key={String(id)}
                        icon="download"
                        onClick={() =>
                          void downloadFile(
                            String(id),
                            text(selected.path).split("/").pop() || "file",
                          ).catch((error) => notice(error.message))
                        }
                      >
                        {index === 0 ? "Download before" : "Download after"}
                      </Button>
                    ))}
                </div>
              )}
            </div>
          </>
        ) : (
          <div className="changes-panel-empty">
            <div className="changes-panel-empty-icon" aria-hidden="true">
              <Glyph name="diff" size={26} />
            </div>
            <h3>No changes captured.</h3>
            <p>Capture a snapshot to review file differences.</p>
            <Button primary icon="diff" onClick={capture}>
              Capture changes
            </Button>
          </div>
        )}
        {!!files.row.next_cursor && (
          <Button
            onClick={() =>
              void api
                .list("listChangeFiles", { path: { changeset_id: proposalId } })
                .then((rows) =>
                  api.set(
                    "listChangeFiles",
                    { path: { changeset_id: proposalId } },
                    { ...files.row, items: rows, next_cursor: null },
                  ),
                )
                .catch((error) => notice(error.message))
            }
          >
            Load more
          </Button>
        )}
        {!direct && (
          <div className="review-footer">
            {review ? (
              <>
                <div className="actions">
                  <Button
                    icon="check"
                    disabled={busy || !selected || !!selected.applied}
                    onClick={() => void decide("accept")}
                  >
                    Accept file
                  </Button>
                  <Button
                    disabled={busy || !selected || !!selected.applied}
                    onClick={() => void decide("reject")}
                  >
                    Reject file
                  </Button>
                  <Button
                    disabled={busy || !files.rows.length}
                    onClick={() => void decide("accept", true)}
                  >
                    Accept all
                  </Button>
                </div>
                <Button
                  primary
                  disabled={
                    busy ||
                    !files.rows.some(
                      (file) => file.decision === "accepted" && !file.applied,
                    )
                  }
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const allFiles = files.row.next_cursor
                        ? await api.list("listChangeFiles", {
                            path: { changeset_id: proposalId },
                          })
                        : files.rows;
                      openAction({
                        operation: "applyChanges",
                        options: {
                          path: { changeset_id: proposalId },
                          headers: versionHeaders(
                            proposal.row,
                            proposal.response?.headers.etag,
                          ),
                        },
                        initial: applyRequest(proposal.row, allFiles),
                      });
                    } catch (error) {
                      notice(
                        error instanceof Error ? error.message : String(error),
                      );
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Apply accepted files
                </Button>
                <p className="small muted">
                  Applies reviewed files to the original workspace. No commit or
                  push.
                </p>
              </>
            ) : (
              <>
                <span className="muted small">
                  {files.rows.filter((f) => f.applied).length} /{" "}
                  {number(proposal.row.file_count)} applied
                </span>
                <Button
                  icon="review"
                  disabled={!files.rows.length}
                  onClick={() => setReview(true)}
                >
                  Review changes
                </Button>
              </>
            )}
          </div>
        )}
      </section>
    </Localized>
  );
}
