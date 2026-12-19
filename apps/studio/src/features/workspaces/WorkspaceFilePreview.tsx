import { useEffect, useState } from "react";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import type { Schemas } from "../../../../../packages/client-sdk/generated/models";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { FolderDisclosureIcon } from "../shared/FolderDisclosureIcon";
import { FileSourceView } from "./FileSourceView";
import "./workspace-file-preview.css";

type Preview = Schemas["WorkspacePreview"];
type Entry = Schemas["WorkspacePreviewEntry"];
type TreeProps = {
  workspaceId: string;
  selected: string;
  select(path: string): void;
};

function usePreview(
  workspaceId: string,
  path: string,
  offset = 0,
  full = false,
) {
  const [data, setData] = useState<Preview>();
  const [error, setError] = useState("");
  const { connected } = useClient();
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    setError("");
    setData(undefined);
    void request("getWorkspacePreview", {
      path: { workspace_id: workspaceId },
      query: { path, offset, ...(full ? { full: true } : {}) },
      signal: controller.signal,
    })
      .then(({ data }) => {
        if (!controller.signal.aborted) setData(data);
      })
      .catch((reason: Error) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [workspaceId, path, offset, full, connected]);
  return { data, error };
}

function Directory({ path, ...tree }: TreeProps & { path: string }) {
  const t = useTranslation();
  const [offset, setOffset] = useState(0);
  const [previous, setPrevious] = useState<Entry[]>([]);
  const [open, setOpen] = useState<string[]>([]);
  const { data, error } = usePreview(tree.workspaceId, path, offset);
  const entries = [
    ...new Map(
      [...previous, ...(data?.entries || [])].map((entry) => [
        entry.path,
        entry,
      ]),
    ).values(),
  ];
  return (
    <ul className="workspace-file-branch">
      {entries.map((entry) => {
        const folder = entry.kind === "directory";
        const expanded = open.includes(entry.path);
        const label = entry.path.split("/").at(-1);
        return (
          <li key={entry.path}>
            <button
              className={folder ? "folder-disclosure" : undefined}
              aria-expanded={folder ? expanded : undefined}
              aria-current={
                !folder && tree.selected === entry.path ? "true" : undefined
              }
              title={entry.path}
              onClick={() =>
                folder
                  ? setOpen(
                      expanded
                        ? open.filter((item) => item !== entry.path)
                        : [...open, entry.path],
                    )
                  : tree.select(entry.path)
              }
            >
              {folder ? (
                <FolderDisclosureIcon expanded={expanded} />
              ) : (
                <Glyph name="text" size={15} />
              )}
              <span>{label}</span>
            </button>
            {folder && expanded && <Directory path={entry.path} {...tree} />}
          </li>
        );
      })}
      {error && <li role="alert">{error}</li>}
      {!data && !error && <li className="file-tree-hint">{t("Loading…")}</li>}
      {!!data && !entries.length && (
        <li className="file-tree-hint">{t("Empty folder")}</li>
      )}
      {data?.next_offset != null && (
        <li>
          <button
            onClick={() => {
              setPrevious(entries);
              setOffset(data.next_offset!);
            }}
          >
            {t("Load more")}
          </button>
        </li>
      )}
    </ul>
  );
}

function FileBody({
  workspaceId,
  path,
  onRefresh,
}: {
  workspaceId: string;
  path: string;
  onRefresh: () => void;
}) {
  const t = useTranslation();
  const { data, error } = usePreview(workspaceId, path, 0, true);
  if (error)
    return (
      <p className="file-preview-hint" role="alert">
        {error}
      </p>
    );
  if (!data) return <p className="file-preview-hint">{t("Loading…")}</p>;
  if (data.kind === "image" && data.content_base64)
    return (
      <img
        className="workspace-file-image"
        alt={path}
        src={`data:${data.media_type};base64,${data.content_base64}`}
      />
    );
  if (data.kind !== "text")
    return (
      <p className="file-preview-hint">
        {t("No inline preview is available for this file.")}
      </p>
    );
  return data.page ? (
    <FileSourceView
      path={path}
      workspaceId={workspaceId}
      first={data.page}
      onRefresh={onRefresh}
    />
  ) : (
    <p className="file-preview-hint">
      {t("No inline preview is available for this file.")}
    </p>
  );
}

export function WorkspaceFilePreview({ workspaceId }: { workspaceId: string }) {
  const { api, endpoint } = useClient();
  return (
    <FileExplorer
      key={JSON.stringify([endpoint, api.connectionGeneration, workspaceId])}
      workspaceId={workspaceId}
    />
  );
}

function FileExplorer({ workspaceId }: { workspaceId: string }) {
  const t = useTranslation();
  const visible = usePanelVisible();
  const [opened, setOpened] = useState(visible);
  const [selected, select] = useState("");
  const [revision, refresh] = useState(0);
  useEffect(() => {
    if (visible) setOpened(true);
  }, [visible]);
  if (!workspaceId)
    return (
      <div className="browser-panel-empty">
        <Glyph name="folderOpen" size={28} />
        <p>{t("Select a workspace to preview its files.")}</p>
      </div>
    );
  if (!opened) return null;
  return (
    <section className="workspace-file-preview" aria-label={t("File preview")}>
      <aside aria-label={t("Workspace files")}>
        <header>
          <strong>{t("Workspace files")}</strong>
          <IconButton
            icon="refresh"
            label="Refresh"
            onClick={() => refresh(revision + 1)}
          />
        </header>
        <nav>
          <Directory
            key={revision}
            path="."
            workspaceId={workspaceId}
            selected={selected}
            select={select}
          />
        </nav>
      </aside>
      <article>
        {selected ? (
          <>
            <header title={selected}>
              <Glyph name="text" size={15} />
              <strong>{selected}</strong>
            </header>
            <FileBody
              key={JSON.stringify([selected, revision])}
              workspaceId={workspaceId}
              path={selected}
              onRefresh={() => refresh(revision + 1)}
            />
          </>
        ) : (
          <div className="browser-panel-empty">
            <Glyph name="files" size={28} />
            <p>{t("Select a file to preview its contents.")}</p>
          </div>
        )}
      </article>
    </section>
  );
}
