import type { SerializedDockview } from "dockview-react";

export function omitFromSavedLayout(id: string) {
  return (
    id === "processes" ||
    id === "verification" ||
    /^agent-browser:[a-f0-9]{48}$/.test(id)
  );
}

export function persistentLayout(
  layout: SerializedDockview,
): SerializedDockview {
  const saved = structuredClone(layout);
  type Node = SerializedDockview["grid"]["root"];
  type Group = Exclude<Node["data"], Node[]>;
  const group = (data: Group) => {
    data.views = data.views.filter((id) => !omitFromSavedLayout(id));
    if (!data.views.includes(data.activeView || ""))
      data.activeView = data.views[0];
    if (data.views.length) return true;
    if (saved.activeGroup === data.id) delete saved.activeGroup;
    return false;
  };
  const prune = (node: Node): boolean => {
    if (Array.isArray(node.data)) {
      node.data = node.data.filter(prune);
      return node.data.length > 0;
    }
    return group(node.data);
  };
  prune(saved.grid.root);
  saved.floatingGroups = saved.floatingGroups?.filter((item) =>
    item.grid ? prune(item.grid.root) : item.data ? group(item.data) : false,
  );
  for (const id of Object.keys(saved.panels))
    if (omitFromSavedLayout(id)) delete saved.panels[id];
  return saved;
}
