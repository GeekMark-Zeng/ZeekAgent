import { useQuery } from "../../state/queries";

interface Target {
  id: string;
  goal: string;
}

export function taskDetailOptions({ id, goal }: Target) {
  return { path: { task_id: id }, query: { objective_id: goal } };
}

// The activity panel and work queue share one query. A stale or mismatched
// result must not reveal session links, instructions or execution controls.
export function useTaskDetail(target: Target) {
  const options = taskDetailOptions(target);
  const task = useQuery("getHyperTask", options);
  const mismatch = task.loaded && (task.row.id !== target.id || task.row.objective_id !== target.goal);
  return {
    ...task,
    path: options.path,
    problem: task.error || mismatch ? (task.error?.message || "Source unavailable") : undefined,
  };
}
