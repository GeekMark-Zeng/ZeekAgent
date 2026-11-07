import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { SessionNavigation } from "../conversation/SessionNavigation";
import "./archived-sessions.css";

export function ArchivedSessions() {
  const { workspaceId } = useClient();
  const workspaces = useQuery("listWorkspaces");
  return (
    <section className="settings-section-card archived-sessions">
      <h3>Archived sessions</h3>
      <p className="settings-section-description">
        Open archived sessions, restore them to the sidebar, or delete them.
      </p>
      <SessionNavigation
        workspaces={workspaces.rows}
        archived
        workspaceFilter={workspaceId}
      />
    </section>
  );
}
