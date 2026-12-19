import type { DockviewApi } from "dockview-react";

export function fixSessionGroup(api: DockviewApi) {
  const session = api.getPanel("conversation");
  if (!session) return;
  if (session.api.location.type !== "grid")
    session.api.moveTo({ group: api.addGroup({ direction: "left" }) });
  const misplaced = session.group.panels.filter((panel) => panel !== session);
  if (misplaced.length) {
    const inspector =
      api.groups.find(
        (group) =>
          group !== session.group && group.api.location.type === "grid",
      ) || api.addGroup({ referenceGroup: session.group, direction: "right" });
    for (const panel of misplaced) panel.api.moveTo({ group: inspector });
  }
  session.group.api.locked = "no-drop-target";
  session.group.header.hidden = true;
}

export function protectSessionGroup(api: DockviewApi) {
  const includesSession = (group: (typeof api.groups)[number] | undefined) =>
    !!group?.panels.some((panel) => panel.id === "conversation");
  const listeners = [
    api.onWillDragPanel((event) => {
      if (event.panel.id === "conversation") event.nativeEvent.preventDefault();
    }),
    api.onWillDragGroup((event) => {
      if (includesSession(event.group)) event.nativeEvent.preventDefault();
    }),
    api.onWillShowOverlay((event) => {
      if (
        includesSession(event.group) ||
        event.getData()?.panelId === "conversation"
      )
        event.preventDefault();
    }),
    api.onWillDrop((event) => {
      if (
        includesSession(event.group) ||
        event.getData()?.panelId === "conversation"
      )
        event.preventDefault();
    }),
  ];
  return () => listeners.forEach((listener) => listener.dispose());
}
