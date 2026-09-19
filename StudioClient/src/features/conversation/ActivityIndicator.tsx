export function ActivityIndicator({ tool = false }: { tool?: boolean }) {
  return (
    <span
      className={`activity-indicator ${tool ? "tool-orbit" : "run-activity-wave"}`}
      aria-hidden="true"
    >
      <i />
      <i />
      <i />
      <i />
    </span>
  );
}
