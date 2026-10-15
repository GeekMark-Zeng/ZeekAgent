import { useQuery } from "../../state/queries";
import { SessionNavigation } from "../conversation/SessionNavigation";
import "./archived-sessions.css";

export function ArchivedSessions() {
  const workspaces = useQuery("listWorkspaces");
  return (
    <section className="settings-section-card archived-sessions">
      <h3>Archived sessions</h3>
      <p className="settings-section-description">
        Open archived conversations, restore them to the sidebar, or delete
        them.
      </p>
      <SessionNavigation workspaces={workspaces.rows} archived />
    </section>
  );
}
