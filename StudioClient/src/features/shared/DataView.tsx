import { CodeBlock, MarkdownMessage } from "../../MarkdownMessage";
import { record, records, text, nameOf } from "../../state/records";
import { Badge, Button } from "../../ui";
import { downloadFile, openExternal } from "../../bridge/channel-client";
import { useClient } from "../../state/client-context";
import { Localized } from "../../i18n";

export function DataView({ value }: { value: unknown }) {
  const { notice } = useClient();
  const row = record(value);
  const download = (id: string, filename: string) =>
    void downloadFile(id, filename).catch((error) => notice(error.message));
  return (
    <Localized>
      <div className="data-view">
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
