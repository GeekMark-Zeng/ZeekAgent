export type GoalAction = "on" | "off" | "status";

export function goalCommand(value: string): GoalAction | "invalid" | null {
  const command = value.trim();
  if (!/^\/goal(?:\s|$)/.test(command)) return null;
  const match = command.match(/^\/goal(?:\s+(on|off|status))?$/);
  return match ? (match[1] as GoalAction | undefined) || "on" : "invalid";
}
