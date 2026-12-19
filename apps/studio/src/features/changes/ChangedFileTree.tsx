import {
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
} from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { changeFileKey, type DeliveryChange } from "./use-change-overview";

interface Entry {
  name: string;
  path: string;
  children: Map<string, Entry>;
  file?: RecordValue;
}

function tree(files: RecordValue[]) {
  const root: Entry = { name: "", path: "", children: new Map() };
  for (const file of files) {
    let parent = root;
    for (const name of text(file.path).split("/")) {
      const path = parent.path ? `${parent.path}/${name}` : name;
      if (!parent.children.has(name))
        parent.children.set(name, { name, path, children: new Map() });
      parent = parent.children.get(name)!;
    }
    parent.file = file;
  }
  return root;
}

export function ChangedFileTree({
  files,
  label,
  area,
  selected,
  reveal,
  onSelect,
}: {
  files: RecordValue[];
  label: string;
  area?: string;
  selected?: RecordValue;
  reveal?: DeliveryChange;
  onSelect: (file: RecordValue) => void;
}) {
  const t = useTranslation();
  const prefix = useId();
  const root = useMemo(() => tree(files), [files]);
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [focused, setFocused] = useState("");
  const visible = usePanelVisible();
  const selectedButton = useRef<HTMLButtonElement>(null);
  const lastReveal = useRef<DeliveryChange>(undefined);
  useLayoutEffect(() => {
    if (!visible || !reveal || reveal === lastReveal.current) return;
    const parents = [...closed].filter((path) =>
      reveal.path.startsWith(path + "/"),
    );
    if (parents.length) {
      setClosed(new Set([...closed].filter((path) => !parents.includes(path))));
      return;
    }
    if (selectedButton.current) {
      lastReveal.current = reveal;
      selectedButton.current.focus({ preventScroll: true });
      selectedButton.current.scrollIntoView?.({
        block: "nearest",
        inline: "nearest",
      });
    }
  }, [visible, reveal, closed]);
  const visiblePath = (path: string) => {
    if (!path || [...closed].some((parent) => path.startsWith(parent + "/")))
      return false;
    let node: Entry | undefined = root;
    for (const part of path.split("/")) node = node?.children.get(part);
    return !!node;
  };
  const tabStop = visiblePath(focused)
    ? focused
    : selected && visiblePath(text(selected.path))
      ? text(selected.path)
      : root.children.values().next().value?.path;
  const toggle = (path: string, collapse = !closed.has(path)) =>
    setClosed((previous) => {
      const next = new Set(previous);
      if (collapse) next.add(path);
      else next.delete(path);
      return next;
    });
  const keyboard = (event: KeyboardEvent<HTMLUListElement>) => {
    const item = (event.target as HTMLElement).closest<HTMLButtonElement>(
      "[role=treeitem]",
    );
    if (!item) return;
    const nodes = [
      ...event.currentTarget.querySelectorAll<HTMLButtonElement>(
        "[role=treeitem]",
      ),
    ];
    const index = nodes.indexOf(item);
    let next = index;
    const path = item.dataset.path!;
    const depth = Number(item.getAttribute("aria-level"));
    if (event.key === "ArrowDown") next = Math.min(index + 1, nodes.length - 1);
    else if (event.key === "ArrowUp") next = Math.max(index - 1, 0);
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = nodes.length - 1;
    else if (event.key === "ArrowRight" && item.hasAttribute("aria-expanded")) {
      if (closed.has(path)) toggle(path, false);
      else next = Math.min(index + 1, nodes.length - 1);
    } else if (event.key === "ArrowLeft") {
      if (item.getAttribute("aria-expanded") === "true") toggle(path, true);
      else
        for (let i = index - 1; i >= 0; i--) {
          if (Number(nodes[i].getAttribute("aria-level")) < depth) {
            next = i;
            break;
          }
        }
    } else return;
    event.preventDefault();
    nodes[next]?.focus();
    setFocused(nodes[next]?.dataset.path || "");
  };
  const render = (entry: Entry, depth: number): React.ReactNode =>
    [...entry.children.values()]
      .sort(
        (a, b) =>
          Number(!!a.file) - Number(!!b.file) || a.name.localeCompare(b.name),
      )
      .map((node) => {
        const directory = !node.file;
        const open = !closed.has(node.path);
        const active =
          !!node.file &&
          !!selected &&
          changeFileKey(node.file) === changeFileKey(selected);
        const groupId = `${prefix}-${encodeURIComponent(node.path)}`;
        return (
          <li key={node.path} role="none">
            <button
              type="button"
              role="treeitem"
              ref={active ? selectedButton : undefined}
              aria-level={depth + 1}
              aria-expanded={directory ? open : undefined}
              aria-owns={directory && open ? groupId : undefined}
              aria-selected={directory ? undefined : active}
              aria-label={
                directory
                  ? `${node.path}/`
                  : area
                    ? `${t(label)}: ${node.path}`
                    : node.path
              }
              data-path={node.path}
              tabIndex={tabStop === node.path ? 0 : -1}
              style={{ "--tree-depth": depth } as CSSProperties}
              onFocus={() => setFocused(node.path)}
              onClick={() =>
                directory ? toggle(node.path) : onSelect(node.file!)
              }
            >
              <Glyph
                name={directory ? (open ? "caret" : "chevron") : "file"}
                size={14}
              />
              {directory && <Glyph name="folder" size={14} />}
              <span className="change-tree-name" data-no-i18n>
                {node.name}
              </span>
              {!directory && (
                <span className="change-line-stats" data-no-i18n>
                  {typeof node.file!.added_lines === "number" &&
                  typeof node.file!.deleted_lines === "number" ? (
                    <>
                      <em>+{node.file!.added_lines}</em>
                      <b>-{node.file!.deleted_lines}</b>
                    </>
                  ) : (
                    <span>—</span>
                  )}
                </span>
              )}
            </button>
            {directory && open && (
              <ul id={groupId} role="group">
                {render(node, depth + 1)}
              </ul>
            )}
          </li>
        );
      });
  return (
    <section className="change-file-group">
      <h4>
        {t(label)}
        <span>{files.length}</span>
      </h4>
      <ul
        className="change-file-tree"
        role="tree"
        aria-label={t(label)}
        onKeyDown={keyboard}
      >
        {render(root, 0)}
      </ul>
    </section>
  );
}
