import { CodeBlock, MarkdownMessage } from "../../MarkdownMessage";
import { record, records, text, nameOf } from "../../../../../packages/client-core/records";
import { Badge, Button } from "../../../../../packages/design-system/ui";
import { downloadFile, openExternal } from "../../../../../packages/desktop-bridge/channel-client";
import { useClient } from "../../state/client-context";
import { Localized } from "../../../../../packages/design-system/i18n";

export function DataView({ value }: { value: unknown }) {
  const { notice, selectSession, openAction } = useClient();
  const row = record(value);
  const artifactIds = [
    ...new Set(
      [
        ...(Array.isArray(row.artifact_ids) ? row.artifact_ids : []),
        row.stdout_artifact_id,
        row.stderr_artifact_id,
        row.archive_artifact_id,
      ].filter((id): id is string => typeof id === "string" && !!id),
    ),
  ];
  const download = (id: string, filename: string) =>
    void downloadFile(id, filename).catch((error) => notice(error.message));
  return (
    <Localized>
      <div className="data-view">
        {row.kind === "fork" && !!row.session_id && (
          <Button
            primary
            icon="fork"
            onClick={() => selectSession(text(row.session_id))}
          >
            Open new branch
          </Button>
        )}
        {!!row.gist_url && (
          <Button
            primary
            icon="right"
            onClick={() =>
              void openExternal(text(row.gist_url)).catch((error) =>
                notice(error.message),
              )
            }
          >
            Open shared session
          </Button>
        )}
        {artifactIds.map((id) => (
          <Button
            key={id}
            icon="download"
            onClick={() => download(id, "artifact")}
          >
            Download artifact
          </Button>
        ))}
        {!!row.installed_resource_id && (
          <Button
            icon="puzzle"
            onClick={() =>
              openAction({
                operation:
                  row.resource_kind === "skill" ? "getSkill" : "getPlugin",
                options: {
                  path: {
                    [row.resource_kind === "skill" ? "skill_id" : "plugin_id"]:
                      text(row.installed_resource_id),
                  },
                },
              })
            }
          >
            Inspect installed resource
          </Button>
        )}
        {!!row.status && <Badge>{text(row.status)}</Badge>}
        {text(row.authorization_url) && (
          <Button
            primary
            icon="right"
            onClick={() =>
              void openExternal(text(row.authorization_url)).catch((error) =>
                notice(error.message),
              )
            }
          >
            Open authorization
          </Button>
        )}
        {!!row.content_url && !!row.id && (
          <Button
            icon="download"
            onClick={() =>
              download(text(row.id), text(row.filename) || "artifact")
            }
          >
            Download file
          </Button>
        )}
        {text(row.artifact_id) && (
          <Button
            icon="download"
            onClick={() =>
              download(text(row.artifact_id), text(row.filename) || "artifact")
            }
          >
            Download file
          </Button>
        )}
        {typeof row.content === "string" && (
          <MarkdownMessage text={row.content} />
        )}
        {typeof row.summary === "string" && (
          <MarkdownMessage text={row.summary} />
        )}
        {records(row.files)
          .filter((file) => typeof file.content === "string")
          .map((file, index) => (
            <details key={text(file.name) || index}>
              <summary>{text(file.name)}</summary>
              {text(file.name).endsWith(".md") ? (
                <MarkdownMessage text={text(file.content)} />
              ) : (
                <CodeBlock language="plaintext" code={text(file.content)} />
              )}
            </details>
          ))}
        {records(row.items).map((item, index) => (
          <details className="result-item" key={text(item.id) || index}>
            <summary>{nameOf(item) || `Item ${index + 1}`}</summary>
            <DataView value={item} />
          </details>
        ))}
        <CodeBlock
          language="json"
          code={JSON.stringify(value ?? null, null, 2)}
        />
      </div>
    </Localized>
  );
}
