import { useMemo } from "react";
import type { RequestOptions } from "../../bridge/channel-client";
import type { Schemas } from "../../contracts/models";
import { TextWindow } from "../changes/ChangeTextViewer";

export function FileSourceView({
  workspaceId,
  path,
  first,
  onRefresh,
}: {
  workspaceId: string;
  path: string;
  first: Schemas["ChangeTextPage"];
  onRefresh(): void;
}) {
  const options = useMemo<RequestOptions>(
    () => ({
      path: { workspace_id: workspaceId },
      query: { path, full: true },
    }),
    [workspaceId, path],
  );
  return (
    <TextWindow
      first={first}
      view="after"
      operation="getWorkspacePreview"
      options={options}
      onRefresh={onRefresh}
      source
    />
  );
}
